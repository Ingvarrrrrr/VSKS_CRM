"""Сервис для плашки «Запланировано, но работа не начата» по субсидии.

Вызывается из app/routers/subsidy_not_started.py
(GET /api/subsidies/{subsidy_id}/not-started).

ПРАВИЛО №6 — переиспользует существующие источники истины:
  - app.auth.object_visibility.ensure_subsidy_visible — видимость субсидии;
  - app.services.feo_plan_fact.planned_item_consumption — остаток плановых
    позиций (учитывает закупки в PLANNED_STATUSES: plan_schedule /
    work_in_progress / contracted / ordered / delivered / paid, не включает
    'planned'/'wishes'/'cancelled'/'split');
  - app.services.feo_planned_item_amount.effective_plan_unit_price — цена за ед.;
  - app.services.feo_plan.build_category_path — путь категории;
  - app.services.purchase_amounts.load_purchase_amounts + aggregate_scope_expr —
    сумма закупки и фильтр рамочных голов;
  - app.services.payroll_visibility.hidden_payroll_category_ids +
    app.services.feo_payroll.purchase_payroll_map — скрытие ФОТ без права.
"""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.object_visibility import ensure_subsidy_visible
from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.user import User
from app.services.feo_payroll import purchase_payroll_map
from app.services.feo_plan import build_category_path
from app.services.feo_plan_fact import planned_item_consumption
from app.services.feo_planned_item_amount import effective_plan_unit_price
from app.services.feo_planned_item_order import planned_item_order_by
from app.services.payroll_visibility import hidden_payroll_category_ids
from app.services.purchase_amounts import aggregate_scope_expr, load_purchase_amounts

_MIN_RESIDUAL_RUB = 0.5


async def get_subsidy_not_started(
    db: AsyncSession,
    current_user: User,
    subsidy_id: int,
) -> dict:
    """Возвращает не начатые плановые позиции (остаток > 0.5 ₽) и закупки
    со статусом 'planned' без двойного счёта."""
    await ensure_subsidy_visible(current_user, subsidy_id, db)

    hidden_cat_ids = await hidden_payroll_category_ids(current_user, db, [subsidy_id])

    cat_rows = (await db.execute(
        select(FeoCategory).where(FeoCategory.subsidy_id == subsidy_id)
    )).scalars().all()
    cat_by_id = {c.id: c for c in cat_rows}
    cat_paths = {cid: build_category_path(cat, cat_by_id) for cid, cat in cat_by_id.items()}

    planned_items_out: list[dict] = []
    residual_by_fpi_id: dict[int, float] = {}

    if cat_by_id:
        fpi_rows = (await db.execute(
            select(FeoPlannedItem)
            .where(FeoPlannedItem.feo_category_id.in_(list(cat_by_id.keys())))
            .where(FeoPlannedItem.is_active.is_(True))
            .order_by(FeoPlannedItem.feo_category_id, *planned_item_order_by())
        )).scalars().all()
        if hidden_cat_ids:
            fpi_rows = [r for r in fpi_rows if r.feo_category_id not in hidden_cat_ids]

        if fpi_rows:
            fpi_ids = [r.id for r in fpi_rows]
            cons_map = await planned_item_consumption(db, fpi_ids)
            for item in fpi_rows:
                planned_amt = float(item.amount or 0)
                planned_qty = float(item.quantity or 0)
                cons = cons_map.get(item.id, {"used": 0.0, "used_qty": 0.0})
                used = float(cons.get("used") or 0.0)
                used_qty = float(cons.get("used_qty") or 0.0)

                closed_by_qty = (
                    (item.payment_mode or "one_time") == "one_time"
                    and planned_qty > 0
                    and used_qty >= planned_qty
                )
                if closed_by_qty:
                    residual_amt = 0.0
                    residual_qty = 0.0
                else:
                    residual_amt = max(planned_amt - used, 0.0)
                    residual_qty = (
                        max(planned_qty - used_qty, 0.0)
                        if item.quantity is not None
                        else 0.0
                    )

                if residual_amt <= _MIN_RESIDUAL_RUB:
                    continue

                unit_price_dec = effective_plan_unit_price(item)
                unit_price = float(unit_price_dec) if unit_price_dec is not None else None
                res_amt_rounded = round(residual_amt, 2)
                residual_by_fpi_id[item.id] = res_amt_rounded
                planned_items_out.append({
                    "feo_planned_item_id": item.id,
                    "feo_category_id": item.feo_category_id,
                    "category_path": cat_paths.get(item.feo_category_id, ""),
                    "name": item.name,
                    "residual_quantity": round(residual_qty, 4),
                    "unit": item.unit,
                    "unit_price": unit_price,
                    "residual_amount": res_amt_rounded,
                })

    purchases = (await db.execute(
        select(Purchase)
        .where(
            Purchase.subsidy_id == subsidy_id,
            Purchase.status == "planned",
            Purchase.stopped_at.is_(None),
            aggregate_scope_expr(),
        )
        .order_by(Purchase.id)
    )).scalars().all()

    if purchases and hidden_cat_ids:
        pmap = await purchase_payroll_map(db, [p.id for p in purchases])
        purchases = [p for p in purchases if not pmap.get(p.id)]

    not_started_purchases_out: list[dict] = []
    purchase_ids = [p.id for p in purchases]
    if purchase_ids:
        amounts_map = await load_purchase_amounts(db, purchase_ids)
        for p in purchases:
            amt_info = amounts_map.get(p.id)
            amt = float(amt_info.effective) if (amt_info and amt_info.effective is not None) else 0.0
            cat = cat_by_id.get(p.feo_category_id) if p.feo_category_id else None
            not_started_purchases_out.append({
                "id": p.id,
                "subject": p.subject or p.item_name or f"Закупка #{p.id}",
                "status": p.status,
                "amount": round(amt, 2),
                "wish_id": p.wish_id,
                "feo_category_name": cat.name if cat else None,
            })

    # planned_item_consumption не вычитает закупки со статусом 'planned' (они
    # отсутствуют в PLANNED_STATUSES). Если 'planned'-закупка уже ссылается на
    # активную плановую позицию из planned_items, вычитаем пересечение, чтобы
    # избежать двойного счёта в total_amount.
    overlap = 0.0
    if purchase_ids and residual_by_fpi_id:
        linked_rows = (await db.execute(
            select(PurchaseItem.feo_planned_item_id, PurchaseItem.total_price)
            .where(
                PurchaseItem.purchase_id.in_(purchase_ids),
                PurchaseItem.feo_planned_item_id.in_(list(residual_by_fpi_id.keys())),
            )
        )).all()
        linked_by_fpi: dict[int, float] = {}
        for fpi_id, item_total in linked_rows:
            linked_by_fpi[fpi_id] = linked_by_fpi.get(fpi_id, 0.0) + float(item_total or 0)
        for fpi_id, linked_amt in linked_by_fpi.items():
            overlap += min(residual_by_fpi_id[fpi_id], max(linked_amt, 0.0))

    planned_sum = sum(it["residual_amount"] for it in planned_items_out)
    purchases_sum = sum(p["amount"] for p in not_started_purchases_out)
    total_amount = round(max(planned_sum + purchases_sum - overlap, 0.0), 2)

    planned_items_count = len(planned_items_out)
    purchases_count = len(not_started_purchases_out)

    return {
        "subsidy_id": subsidy_id,
        "total_amount": total_amount,
        "items_count": planned_items_count + purchases_count,
        "planned_items_count": planned_items_count,
        "purchases_count": purchases_count,
        "planned_items": planned_items_out,
        "not_started_purchases": not_started_purchases_out,
    }
