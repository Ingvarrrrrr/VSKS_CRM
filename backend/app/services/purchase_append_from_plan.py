"""Прямой перенос плановых позиций ФЭО в существующую закупку с авто-пересогласованием.

Вызывается из app/routers/purchase_append_from_plan.py
(POST /api/purchases/{purchase_id}/append-from-plan).

ПРАВИЛО №6 — переиспользует существующие модули, не копирует формулы/проверки:
  - app.auth.object_visibility.ensure_purchase_visible +
    app.routers.purchases._has_purchase_write_access — видимость и право правки;
  - app.services.plan_to_wish.build_items_from_plan — остаток плана и сборка
    позиций (тот же источник, что create_wish_from_plan и wish_append_from_plan);
  - app.services.feo_effective_category.effective_item_feo_category_id и
    app.services.payroll_category_guard — проверка ФОТ-статьи и дефолт item_type;
  - app.services.item_contractor.set_item_contractor — привязка контрагента;
  - app.services.purchase_money_writer.recalc_purchase_money(..., force_plan=True) —
    пересчёт денежных колонок закупки;
  - app.services.wish_distribution._reset_approvals — сброс цепочки WishApproval.
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.object_visibility import ensure_purchase_visible
from app.models.contractor import Contractor
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_comment import PurchaseComment
from app.models.purchase_event import PurchaseEvent
from app.models.purchase_item import PurchaseItem
from app.models.subsidy_approver import SubsidyApprover
from app.models.task import Task, TaskStatus
from app.models.user import User
from app.models.wish import Wish
from app.models.wish_approval import WishApproval
from app.models.wish_item import WishItem
from app.services.dictionaries import HIDDEN_STATUS_LABELS, STATUS_LABELS
from app.services.feo_effective_category import effective_item_feo_category_id
from app.services.item_contractor import set_item_contractor
from app.services.payroll_category_guard import (
    assert_no_goods_in_payroll,
    default_wish_item_type,
)
from app.services.plan_to_wish import PlanToWishItemInput, build_items_from_plan
from app.services.purchase_append_prepare import prepare_append_items
from app.services.purchase_money_writer import recalc_purchase_money
from app.services.responsible_role import RESPONSIBLE_PLACEHOLDER, is_responsible_role
from app.services.wish_access import _eff_date, _notify_pending_approvers
from app.services.wish_distribution import _reset_approvals

# Запрещены только завершённые / отменённые / разделённые закупки.
FORBIDDEN_PURCHASE_STATUSES: set[str] = {
    "delivered",
    "paid",
    "completed",
    "closed",
    "cancelled",
    "split",
}

_EXTRA_STATUS_LABELS: dict[str, str] = {
    **STATUS_LABELS,
    **HIDDEN_STATUS_LABELS,
    "planned": "Запланирована",
    "completed": "Завершена",
    "closed": "Закрыта",
    "cancelled": "Отменена",
}

# Стадии, на которых закупка уже в работе / на согласовании / в договоре.
_ACTIVE_REAPPROVAL_PURCHASE_STATUSES: set[str] = {
    "work_in_progress",
    "contracted",
    "ordered",
}


async def _sync_purchase_feo_header_after_append(
    purchase: Purchase,
    old_header_cat_id: Optional[int],
    old_per_item: bool,
    db: AsyncSession,
) -> None:
    """Пересчитывает feo_category_id / feo_per_item шапки закупки с сохранением
    эффективной категории у уже существующих позиций (если у них была None)."""
    all_items = (await db.execute(
        select(PurchaseItem).where(PurchaseItem.purchase_id == purchase.id)
    )).scalars().all()
    effective_cats: set[int] = set()
    for pi in all_items:
        eff_cat = effective_item_feo_category_id(old_per_item, old_header_cat_id, pi.feo_category_id)
        if eff_cat is not None:
            effective_cats.add(eff_cat)

    if len(effective_cats) == 1:
        purchase.feo_category_id = next(iter(effective_cats))
        purchase.feo_per_item = False
    elif len(effective_cats) > 1:
        for pi in all_items:
            if pi.feo_category_id is None and old_header_cat_id is not None:
                pi.feo_category_id = old_header_cat_id
        purchase.feo_category_id = None
        purchase.feo_per_item = True


async def _cancel_open_approval_tasks(purchase_id: int, db: AsyncSession) -> None:
    try:
        tasks_res = await db.execute(
            select(Task).where(
                Task.purchase_id == purchase_id,
                Task.category == "Согласование",
                Task.status == TaskStatus.todo,
            )
        )
        for task in tasks_res.scalars().all():
            task.status = TaskStatus.cancelled
    except Exception:
        pass  # best-effort


async def _create_approvals_from_subsidy(
    purchase: Purchase,
    db: AsyncSession,
) -> list[PurchaseApproval]:
    if not purchase.subsidy_id:
        return []
    approvers = (await db.execute(
        select(SubsidyApprover)
        .where(
            SubsidyApprover.subsidy_id == purchase.subsidy_id,
            SubsidyApprover.is_default.is_(True),
        )
        .order_by(SubsidyApprover.order_num)
    )).scalars().all()
    if not approvers:
        return []

    created: list[PurchaseApproval] = []
    for sa in approvers:
        if is_responsible_role(sa.role_name):
            resolved_uid = purchase.assigned_user_id or purchase.service_note_by
            resolved_name = ""
            if resolved_uid:
                resolved_user = await db.get(User, resolved_uid)
                resolved_name = (getattr(resolved_user, "full_name", None) or "").strip() if resolved_user else ""
            if not resolved_name:
                resolved_name = (purchase.responsible_person or "").strip()
            if not resolved_name:
                resolved_name = RESPONSIBLE_PLACEHOLDER
            pa = PurchaseApproval(
                purchase_id=purchase.id,
                subsidy_approver_id=sa.id,
                order_num=sa.order_num,
                role_name=sa.role_name,
                approver_full_name=resolved_name,
                user_id=resolved_uid,
                status="pending",
            )
        else:
            pa = PurchaseApproval(
                purchase_id=purchase.id,
                subsidy_approver_id=sa.id,
                order_num=sa.order_num,
                role_name=sa.role_name,
                approver_full_name=sa.full_name,
                user_id=sa.user_id,
                status="pending",
            )
        db.add(pa)
        created.append(pa)
    return created


async def _trigger_reapproval_if_needed(
    purchase: Purchase,
    wish: Optional[Wish],
    added_names: list[str],
    db: AsyncSession,
    current_user: User,
) -> tuple[bool, Optional[str]]:
    """Инициирует пересогласование заявки и/или закупки, если они уже были
    согласованы или находятся в работе / на стадии договора."""
    existing_pa = (await db.execute(
        select(PurchaseApproval)
        .where(PurchaseApproval.purchase_id == purchase.id)
        .order_by(PurchaseApproval.order_num)
    )).scalars().all()

    existing_wa: list[WishApproval] = []
    if wish is not None:
        existing_wa = (await db.execute(
            select(WishApproval)
            .where(WishApproval.wish_id == wish.id)
            .order_by(WishApproval.order_num)
        )).scalars().all()

    purchase_needs_reapproval = (
        purchase.approval_status in ("approved", "in_progress")
        or purchase.status in _ACTIVE_REAPPROVAL_PURCHASE_STATUSES
    )
    wish_needs_reapproval = (
        wish is not None and wish.status in ("approved", "converted", "submitted")
    )
    if not purchase_needs_reapproval and not wish_needs_reapproval:
        return False, None

    reasons: list[str] = []

    if wish is not None and wish.status in ("approved", "converted", "submitted"):
        if existing_wa:
            await _reset_approvals(wish.id, db)
            wish.status = "submitted"
            wish.approved_by = None
            wish.rejected_by = None
            wish.rejected_at = None
            wish.rejection_reason = None
            reasons.append("цепочка согласования заявки сброшена на повторное согласование")
        elif wish.status in ("approved", "converted"):
            wish.status = "submitted"
            wish.approved_by = None
            wish.rejected_by = None
            wish.rejected_at = None
            wish.rejection_reason = None
            reasons.append("заявка возвращена на повторное согласование")

    if existing_pa:
        for pa in existing_pa:
            pa.status = "pending"
            pa.decided_at = None
            pa.decided_by_user_id = None
            pa.decided_by_username = None
            pa.decided_by_ip = None
            pa.comment = None
            pa.signature_data = None
            pa.signature_algorithm = None
            pa.signature_hash = None
        purchase.approval_status = "in_progress"
        await _cancel_open_approval_tasks(purchase.id, db)
        reasons.append("цепочка согласования закупки перезапущена")
    else:
        created_pa = await _create_approvals_from_subsidy(purchase, db)
        if created_pa:
            purchase.approval_status = "in_progress"
            if not purchase.approval_mode:
                purchase.approval_mode = "sequential"
            if not purchase.approval_sign_type:
                purchase.approval_sign_type = "electronic"
            reasons.append("запущено согласование закупки по маршруту субсидии")
        elif purchase.approval_status in ("approved", "in_progress"):
            purchase.approval_status = None
            await _cancel_open_approval_tasks(purchase.id, db)
            reasons.append("статус согласования закупки сброшен для пересогласования")
        elif purchase.status in ("contracted", "ordered"):
            reasons.append("закупка на стадии договора/заказа — требуется пересогласование")
        elif purchase.status == "work_in_progress":
            reasons.append("закупка в работе — требуется пересогласование")

    if not reasons:
        return False, None

    preview_names = ", ".join(added_names[:3])
    if len(added_names) > 3:
        preview_names += f" и ещё {len(added_names) - 3}"
    reason_text = f"Добавлены позиции из плана ФЭО ({preview_names}): {'; '.join(reasons)}"

    db.add(PurchaseEvent(
        purchase_id=purchase.id,
        user_id=getattr(current_user, "id", None),
        event_type="approval_restarted",
        data={
            "reason": reason_text,
            "purchase_approval_status": purchase.approval_status,
            "wish_id": wish.id if wish else None,
            "wish_status": wish.status if wish else None,
        },
    ))
    return True, reason_text


async def append_items_from_plan_to_purchase(
    db: AsyncSession,
    current_user: User,
    purchase_id: int,
    items: list[PlanToWishItemInput],
    subsidy_id: Optional[int] = None,
) -> dict:
    """POST /api/purchases/{purchase_id}/append-from-plan — основной сервис."""
    from app.routers.purchases import _has_purchase_write_access, is_framework_head

    purchase = await ensure_purchase_visible(current_user, purchase_id, db)
    if not await _has_purchase_write_access(current_user, db):
        raise HTTPException(403, "Нет прав на редактирование этой закупки")

    if purchase.stopped_at is not None:
        raise HTTPException(400, "Закупка остановлена — добавить позиции из плана нельзя")

    if is_framework_head(purchase):
        raise HTTPException(
            400,
            "Нельзя добавить позиции из плана в головной рамочный договор — выберите конкретную закупку (заказ) по этому договору",
        )

    if purchase.status in FORBIDDEN_PURCHASE_STATUSES:
        label = _EXTRA_STATUS_LABELS.get(purchase.status, purchase.status)
        raise HTTPException(
            400,
            f"Нельзя добавить позиции из плана в закупку со статусом «{label}»",
        )

    if subsidy_id is not None and purchase.subsidy_id != subsidy_id:
        raise HTTPException(
            400,
            f"Закупка №{purchase_id} относится к другой субсидии, а не выбранной ({subsidy_id})",
        )

    if not purchase.subsidy_id:
        raise HTTPException(400, "Закупка не привязана к субсидии — добавить позиции из плана нельзя")

    prepared_items = await prepare_append_items(db, items)
    item_dicts, _warnings, _categories_used, _subsidy = await build_items_from_plan(
        db, purchase.subsidy_id, prepared_items,
    )

    wish: Optional[Wish] = None
    if purchase.wish_id is not None:
        wish = await db.get(Wish, purchase.wish_id)

    contractor_obj: Optional[Contractor] = None
    contractor_id = purchase.contractor_id or (getattr(wish, "contractor_id", None) if wish else None)
    if contractor_id:
        contractor_obj = await db.get(Contractor, contractor_id)
    contractor_name_fallback = getattr(wish, "contractor_name", None) if wish else None

    old_header_cat_id = purchase.feo_category_id
    old_per_item = bool(getattr(purchase, "feo_per_item", False))

    created_wish_items: list[Optional[WishItem]] = []
    for item_data in item_dicts:
        item_cat_id = item_data.get("feo_category_id")
        item_type = default_wish_item_type(item_data)
        await assert_no_goods_in_payroll(db, item_cat_id, [{
            "item_name": item_data.get("item_name", ""),
            "item_type": item_type,
        }])

        if wish is not None:
            wi = WishItem(
                wish_id=wish.id,
                product_id=item_data.get("product_id"),
                item_name=item_data.get("item_name", ""),
                item_type=item_type,
                quantity=item_data.get("quantity", 1),
                unit=item_data.get("unit", "шт"),
                unit_price=item_data.get("unit_price", 0),
                total_price=item_data.get("total_price", 0),
                country_origin=item_data.get("country_origin", "РФ"),
                feo_category_id=item_cat_id,
                feo_planned_item_id=item_data.get("feo_planned_item_id"),
                over_plan=item_data.get("over_plan", False),
                from_plan=True,
            )
            db.add(wi)
            created_wish_items.append(wi)
        else:
            created_wish_items.append(None)

    if wish is not None:
        await db.flush()

    created_purchase_items: list[PurchaseItem] = []
    for wi, item_data in zip(created_wish_items, item_dicts):
        needed_date = _eff_date(wish, wi) if (wish is not None and wi is not None) else purchase.execution_term
        pi = PurchaseItem(
            purchase_id=purchase.id,
            product_id=item_data.get("product_id"),
            item_name=item_data.get("item_name", ""),
            item_type=default_wish_item_type(item_data),
            quantity=item_data.get("quantity", 1),
            unit=item_data.get("unit", "шт"),
            unit_price=item_data.get("unit_price", 0),
            total_price=item_data.get("total_price", 0),
            planned_quantity=item_data.get("quantity", 1),
            planned_unit_price=item_data.get("unit_price", 0),
            planned_total=item_data.get("total_price", 0),
            country_origin=item_data.get("country_origin", "РФ"),
            feo_category_id=item_data.get("feo_category_id"),
            feo_planned_item_id=item_data.get("feo_planned_item_id"),
            over_plan=item_data.get("over_plan", False),
            needed_date=needed_date,
            wish_item_id=wi.id if wi is not None else None,
            from_plan=True,
        )
        set_item_contractor(pi, contractor=contractor_obj, name=contractor_name_fallback)
        db.add(pi)
        created_purchase_items.append(pi)

    await db.flush()
    await _sync_purchase_feo_header_after_append(purchase, old_header_cat_id, old_per_item, db)
    if wish is not None and purchase.feo_per_item and not wish.feo_per_item:
        old_wish_cat = wish.feo_category_id
        if old_wish_cat is not None:
            wish_items_all = (await db.execute(
                select(WishItem).where(WishItem.wish_id == wish.id)
            )).scalars().all()
            for existing_wi in wish_items_all:
                if existing_wi.feo_category_id is None:
                    existing_wi.feo_category_id = old_wish_cat
        wish.feo_category_id = purchase.feo_category_id
        wish.feo_per_item = True

    await recalc_purchase_money(db, purchase, force_plan=True)

    added_names = [pi.item_name for pi in created_purchase_items]
    reapproval_triggered, reapproval_reason = await _trigger_reapproval_if_needed(
        purchase, wish, added_names, db, current_user,
    )

    db.add(PurchaseEvent(
        purchase_id=purchase.id,
        user_id=getattr(current_user, "id", None),
        event_type="items_appended_from_plan",
        data={
            "added_count": len(created_purchase_items),
            "items": [
                {
                    "feo_planned_item_id": pi.feo_planned_item_id,
                    "item_name": pi.item_name,
                    "quantity": float(pi.quantity or 0),
                    "total_price": float(pi.total_price or 0),
                }
                for pi in created_purchase_items
            ],
            "reapproval_triggered": reapproval_triggered,
            "reapproval_reason": reapproval_reason,
        },
    ))

    if getattr(current_user, "id", None) is not None:
        comment_text = f"Добавлены позиции из плана ФЭО ({len(created_purchase_items)} шт.): {', '.join(added_names)}."
        if reapproval_triggered and reapproval_reason:
            comment_text += f" {reapproval_reason}."
        db.add(PurchaseComment(
            purchase_id=purchase.id,
            user_id=current_user.id,
            user_name=getattr(current_user, "full_name", None) or getattr(current_user, "username", None),
            text=comment_text,
        ))

    await db.commit()

    if reapproval_triggered and wish is not None and wish.status == "submitted":
        requester_name = getattr(current_user, "full_name", None) or getattr(current_user, "username", "")
        await _notify_pending_approvers(wish, db, requester_name)

    return {
        "purchase_id": purchase.id,
        "wish_id": purchase.wish_id,
        "added_count": len(created_purchase_items),
        "reapproval_triggered": reapproval_triggered,
        "reapproval_reason": reapproval_reason,
    }
