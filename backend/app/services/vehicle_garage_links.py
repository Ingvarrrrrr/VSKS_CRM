"""Сервисные хелперы привязки и поиска закупок для 3D-гаража автомобиля."""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contractor import Contractor
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.vehicle_repair import VehicleRepair
from app.schemas.vehicle_garage import (
    GarageLinkPurchaseIn,
    GarageLinkPurchaseOut,
    GarageLinkablePurchaseOut,
)
from app.services.purchase_amounts import load_purchase_amounts


def _resolve_purchase_number_str(purchase: Purchase) -> Optional[str]:
    if purchase.purchase_number is not None:
        return str(purchase.purchase_number)
    return purchase.order_number or purchase.registry_number


def _resolve_purchase_date(purchase: Purchase) -> Optional[date]:
    return (
        purchase.contract_date
        or purchase.order_date
        or purchase.procurement_planned_date
        or purchase.delivery_date
    )


async def search_linkable_purchases(
    db: AsyncSession,
    *,
    q: Optional[str] = None,
    limit: int = 30,
) -> List[GarageLinkablePurchaseOut]:
    """Поиск закупок для привязки к ТС в 3D-гараже (сортировка id DESC)."""
    stmt = select(Purchase)
    cleaned = (q or "").strip()
    if cleaned:
        like = f"%{cleaned}%"
        stmt = stmt.where(
            or_(
                Purchase.subject.ilike(like),
                cast(Purchase.purchase_number, String).ilike(like),
                select(PurchaseItem.id)
                .where(
                    PurchaseItem.purchase_id == Purchase.id,
                    PurchaseItem.item_name.ilike(like),
                )
                .exists(),
                select(Contractor.id)
                .where(
                    Contractor.id == Purchase.contractor_id,
                    Contractor.name.ilike(like),
                )
                .exists(),
            )
        )

    stmt = stmt.order_by(Purchase.id.desc()).limit(limit)
    purchases = (await db.execute(stmt)).scalars().all()
    if not purchases:
        return []

    purchase_ids = [p.id for p in purchases]
    amounts_map = await load_purchase_amounts(db, purchase_ids)

    count_rows = (
        await db.execute(
            select(PurchaseItem.purchase_id, func.count(PurchaseItem.id))
            .where(PurchaseItem.purchase_id.in_(purchase_ids))
            .group_by(PurchaseItem.purchase_id)
        )
    ).all()
    items_count_map: Dict[int, int] = {pid: int(cnt) for pid, cnt in count_rows}

    vehicle_ids = list({p.vehicle_id for p in purchases if p.vehicle_id is not None})
    plate_map: Dict[int, Optional[str]] = {}
    if vehicle_ids:
        plate_rows = (
            await db.execute(
                select(Vehicle.id, Vehicle.plate).where(Vehicle.id.in_(vehicle_ids))
            )
        ).all()
        plate_map = {vid: plate for vid, plate in plate_rows}

    result: List[GarageLinkablePurchaseOut] = []
    for p in purchases:
        pa = amounts_map.get(p.id)
        eff = pa.effective if pa is not None else None
        result.append(
            GarageLinkablePurchaseOut(
                id=p.id,
                purchase_number=_resolve_purchase_number_str(p),
                subject=p.subject or p.item_name,
                purchase_date=_resolve_purchase_date(p),
                status=p.status,
                total_amount=round(float(eff), 2) if eff is not None else None,
                items_count=items_count_map.get(p.id, 0),
                vehicle_id=p.vehicle_id,
                vehicle_plate=plate_map.get(p.vehicle_id) if p.vehicle_id is not None else None,
            )
        )
    return result


async def link_purchase_to_vehicle(
    db: AsyncSession,
    *,
    vehicle: Vehicle,
    body: GarageLinkPurchaseIn,
    current_user: User,
) -> GarageLinkPurchaseOut:
    """Привязать закупку к ТС и опционально к ремонту (или создать новый ремонт)."""
    purchase = await db.get(Purchase, body.purchase_id)
    if purchase is None:
        raise HTTPException(status_code=404, detail="Закупка не найдена")

    if purchase.vehicle_id is None:
        purchase.vehicle_id = vehicle.id

    result_repair_id: Optional[int] = None
    if body.repair_id is not None:
        repair = await db.get(VehicleRepair, body.repair_id)
        if repair is None or repair.vehicle_id != vehicle.id:
            raise HTTPException(status_code=404, detail="Ремонт не найден")
        repair.purchase_id = purchase.id
        result_repair_id = repair.id

    if body.create_repair:
        contractor_name: Optional[str] = None
        if purchase.contractor_id is not None:
            contractor = await db.get(Contractor, purchase.contractor_id)
            if contractor is not None:
                contractor_name = contractor.name

        amounts_map = await load_purchase_amounts(db, [purchase.id])
        pa = amounts_map.get(purchase.id)
        cost_amount = pa.effective if pa is not None else None

        desc = (
            (body.repair_description or "").strip()
            or purchase.subject
            or f"Закупка №{purchase.purchase_number or purchase.id}"
        )
        performer = (body.performed_by_name or "").strip() or contractor_name
        mileage = (
            body.mileage_at_repair
            if body.mileage_at_repair is not None
            else vehicle.current_odometer_km
        )

        new_repair = VehicleRepair(
            vehicle_id=vehicle.id,
            purchase_id=purchase.id,
            date=body.repair_date or date.today(),
            description=desc,
            cost_amount=cost_amount,
            mileage_at_repair=mileage,
            performed_by_name=performer,
            status="done",
            created_by_id=current_user.id,
        )
        db.add(new_repair)
        await db.flush()
        result_repair_id = new_repair.id

    await db.commit()
    return GarageLinkPurchaseOut(
        ok=True,
        purchase_id=purchase.id,
        repair_id=result_repair_id,
    )


async def unlink_purchase_from_vehicle(
    db: AsyncSession,
    *,
    vehicle_id: int,
    purchase_id: int,
) -> dict:
    """Отвязать закупку, её позиции и ремонты данного ТС от ТС."""
    purchase = await db.get(Purchase, purchase_id)
    if purchase is None:
        raise HTTPException(status_code=404, detail="Закупка не найдена")

    if purchase.vehicle_id == vehicle_id:
        purchase.vehicle_id = None

    repairs = (
        await db.execute(
            select(VehicleRepair).where(
                VehicleRepair.vehicle_id == vehicle_id,
                VehicleRepair.purchase_id == purchase_id,
            )
        )
    ).scalars().all()
    for rep in repairs:
        rep.purchase_id = None

    items = (
        await db.execute(
            select(PurchaseItem).where(
                PurchaseItem.purchase_id == purchase_id,
                PurchaseItem.vehicle_id == vehicle_id,
            )
        )
    ).scalars().all()
    for it in items:
        it.vehicle_id = None

    await db.commit()
    return {"ok": True}
