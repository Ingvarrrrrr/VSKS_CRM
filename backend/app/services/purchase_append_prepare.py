"""Подготовка и нормализация позиций плана ФЭО перед переносом в закупку.

Вызывается из app/services/purchase_append_from_plan.py перед
build_items_from_plan:
  1. Загружает FeoPlannedItem и подставляет item_name = fpi.name, если
     product_id не выбран и item_name пустой.
  2. Строго проверяет, что у FeoPlannedItem в плане ФЭО заданы и количество
     (quantity > 0), и эффективная цена за единицу (effective_plan_unit_price > 0,
     Правило №6) — суммовые позиции без количества или без цены за ед.
     запрещены (HTTP 400).
"""
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_planned_item import FeoPlannedItem
from app.services.feo_planned_item_amount import effective_plan_unit_price
from app.services.plan_to_wish import PlanToWishItemInput


async def prepare_append_items(
    db: AsyncSession,
    items: list[PlanToWishItemInput],
) -> list[PlanToWishItemInput]:
    """Нормализует входные PlanToWishItemInput перед передачей в build_items_from_plan."""
    if not items:
        raise HTTPException(422, "Список позиций пуст")

    fpi_ids = list(dict.fromkeys(it.feo_planned_item_id for it in items))
    fpi_rows = (await db.execute(
        select(FeoPlannedItem).where(FeoPlannedItem.id.in_(fpi_ids))
    )).scalars().all()
    fpi_by_id: dict[int, FeoPlannedItem] = {fpi.id: fpi for fpi in fpi_rows}
    for pid in fpi_ids:
        if pid not in fpi_by_id:
            row = await db.get(FeoPlannedItem, pid)
            if row is not None:
                fpi_by_id[pid] = row

    prepared: list[PlanToWishItemInput] = []
    for it in items:
        fpi = fpi_by_id.get(it.feo_planned_item_id)
        item_name = (it.item_name or "").strip()
        if it.product_id is None and not item_name and fpi is not None:
            item_name = (fpi.name or "").strip()

        raw_qty = Decimal(str(it.quantity)) if it.quantity is not None else Decimal("0")

        if fpi is not None:
            plan_qty = Decimal(str(fpi.quantity)) if fpi.quantity is not None else None
            plan_up = effective_plan_unit_price(fpi)
            if plan_qty is None or plan_qty <= 0 or plan_up is None or plan_up <= 0:
                raise HTTPException(
                    400,
                    f"Позицию «{fpi.name}» нельзя добавить в закупку: в плане ФЭО должны быть указаны количество и цена за единицу",
                )
            if raw_qty <= 0:
                raise HTTPException(
                    422,
                    f"Количество позиции должно быть больше 0 (плановая позиция {fpi.id})",
                )

        prepared.append(PlanToWishItemInput(
            feo_planned_item_id=it.feo_planned_item_id,
            quantity=raw_qty,
            product_id=it.product_id,
            item_name=item_name or it.item_name,
            unit_price=it.unit_price,
            price_source=it.price_source,
        ))

    return prepared
