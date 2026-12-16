"""Побочные эффекты форвард-перехода статуса закупки (Правило №5/№6 —
вынесены из purchase_transition_core.py для соблюдения лимита < 500 строк).

Реэкспортируются в purchase_transition_core.py ради обратной совместимости
существующих импортов.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.contract_item import ContractItem
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.services.item_forms import item_form_for_purchase_item


async def _autofill_accepted_fields(purchase: Purchase, db: AsyncSession, force: bool = False) -> int:
    """Единственная реализация автозаполнения стадии «Приняли»/«Поставка» при
    переходе в delivered или ручном переносе из договора (force=True) — ПРАВИЛО №6.

    Для обычных позиций пишет accepted_name/accepted_quantity/accepted_unit; для
    позиций со спец-формой (проживание/питание/перевозки/билеты) сохраняет
    снимок спец-полей в it.extra_attrs['_accepted'] = {extra_attrs, unit_price,
    total, item_form} и синхронизирует final_unit_price / final_total."""
    items_res = await db.execute(
        select(PurchaseItem).where(PurchaseItem.purchase_id == purchase.id)
    )
    items = items_res.scalars().all()
    if not items:
        return 0
    item_ids = [it.id for it in items]
    ci_res = await db.execute(
        select(ContractItem).where(ContractItem.source_item_id.in_(item_ids))
    )
    ci_by_source: dict[int, ContractItem] = {}
    for ci in ci_res.scalars().all():
        if ci.source_item_id not in ci_by_source:
            ci_by_source[ci.source_item_id] = ci
    updated = 0
    for it in items:
        if it.accepted_name is not None and not force:
            continue
        ci = ci_by_source.get(it.id)
        if ci is not None:
            it.accepted_name = ci.name
            it.accepted_quantity = ci.quantity
            it.accepted_unit = ci.unit
        else:
            it.accepted_name = it.item_name
            it.accepted_quantity = it.quantity
            it.accepted_unit = it.unit
        _form = item_form_for_purchase_item(purchase, ci if ci is not None else it)
        if _form:
            _src_raw = (
                ci.extra_attrs if (ci is not None and getattr(ci, "extra_attrs", None))
                else getattr(it, "extra_attrs", None)
            ) or {}
            _src_extra = {k: v for k, v in _src_raw.items() if k != "_accepted"}
            _src_price = ci.unit_price if ci is not None else it.unit_price
            _src_total = ci.total if ci is not None else it.total_price
            _src_form = (getattr(ci, "item_form", None) if ci is not None else None) or getattr(it, "item_form", None)
            _cur_extra = dict(getattr(it, "extra_attrs", None) or {})
            _cur_extra["_accepted"] = {
                "extra_attrs": _src_extra,
                "unit_price": float(_src_price) if _src_price is not None else None,
                "total": float(_src_total) if _src_total is not None else None,
                "item_form": _src_form,
            }
            it.extra_attrs = _cur_extra
            if hasattr(it, "_sa_instance_state"):
                flag_modified(it, "extra_attrs")
            it.final_unit_price = _src_price
            it.final_total = _src_total
        updated += 1
    return updated


async def _notify_status_change(p: Purchase, pid: int, target_status: str, current_user, db: AsyncSession) -> None:
    """Уведомить участников закупки + исполнителей связанных задач об изменении
    статуса — вынесено из apply_purchase_status_transition (план
    2026-10-04-fadm-statement, доработка «confirm атомарен»: при
    commit=False/send_notification=False вызывающий — app/routers/
    purchase_paid_confirmations.py::confirm — копит пройденные статусы и зовёт
    это же самое ЕДИНСТВЕННОЕ место сам, но ТОЛЬКО после успешного коммита
    всей цепочки целиком (ПРАВИЛО №6 — не второй текст уведомления)."""
    try:
        from app.services.sandbox_guard import purchase_is_sandbox
        if await purchase_is_sandbox(db, p):
            raise RuntimeError("sandbox purchase — notifications silenced")
        from app.notifications import notify_purchase_status_changed
        from app.models.purchase_event import PurchaseMember
        from app.models.task import Task, TaskAssignee
        from app.models.user import User

        notify_user_ids: set[int] = set()
        notify_users = []

        members_r = await db.execute(
            select(PurchaseMember).where(PurchaseMember.purchase_id == pid)
        )
        for m in members_r.scalars().all():
            if m.user_id != current_user.id:
                notify_user_ids.add(m.user_id)

        if p.assigned_user_id and p.assigned_user_id != current_user.id:
            notify_user_ids.add(p.assigned_user_id)

        linked_tasks_r = await db.execute(
            select(Task.id).where(Task.purchase_id == pid)
        )
        linked_task_ids = [r[0] for r in linked_tasks_r.all()]
        if linked_task_ids:
            ta_r = await db.execute(
                select(TaskAssignee.user_id).where(
                    TaskAssignee.task_id.in_(linked_task_ids)
                )
            )
            for r in ta_r.all():
                if r[0] != current_user.id:
                    notify_user_ids.add(r[0])

        for uid in notify_user_ids:
            u = await db.get(User, uid)
            if u:
                notify_users.append(u)

        if notify_users:
            await notify_purchase_status_changed(
                p, current_user.full_name or current_user.username,
                target_status, notify_users
            )
    except Exception:
        pass
