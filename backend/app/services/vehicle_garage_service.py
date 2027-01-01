"""Сервис агрегации данных для 3D-гаража автомобиля."""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.organization import Organization
from app.models.product_photo import ProductPhoto
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.vehicle import Vehicle
from app.models.vehicle_body_defect import VehicleBodyDefect
from app.models.vehicle_library import Vehicle3DScan
from app.models.vehicle_repair import VehicleRepair
from app.schemas.vehicle_garage import (
    GarageDefectOut,
    GaragePartOut,
    GarageRepairAttachmentOut,
    GarageRepairOut,
    GarageSummaryMetricsOut,
    Vehicle3DModelOut,
    VehicleGarageOut,
    VehicleGarageSummaryOut,
)
from app.services.product_photo_store import has_photo
from app.services.vehicle_3d_models import get_vehicle_3d_catalog, resolve_vehicle_3d_model
from app.services.vehicle_model_images import resolve_vehicle_model_image_payload


def defect_to_out(defect: VehicleBodyDefect) -> GarageDefectOut:
    """Преобразовать ORM-модель VehicleBodyDefect в Pydantic-схему."""
    user = getattr(defect, "created_by", None)
    return GarageDefectOut(
        id=defect.id,
        vehicle_id=defect.vehicle_id,
        title=defect.title,
        comment=defect.comment,
        zone=defect.zone,
        severity=defect.severity,
        status=defect.status,
        pos_x=defect.pos_x,
        pos_y=defect.pos_y,
        pos_z=defect.pos_z,
        normal_x=defect.normal_x,
        normal_y=defect.normal_y,
        normal_z=defect.normal_z,
        linked_repair_id=defect.linked_repair_id,
        linked_purchase_item_id=defect.linked_purchase_item_id,
        created_by_id=defect.created_by_id,
        created_by_name=(user.full_name or user.username) if user is not None else None,
        created_at=defect.created_at,
        updated_at=defect.updated_at,
    )


async def fetch_org_names(db: AsyncSession, org_ids: List[Optional[int]]) -> Dict[int, str]:
    """Получить словарь {org_id: name} по списку ID организаций."""
    unique = [oid for oid in set(org_ids) if oid is not None]
    if not unique:
        return {}
    rows = (
        await db.execute(select(Organization.id, Organization.name).where(Organization.id.in_(unique)))
    ).all()
    return {r.id: r.name for r in rows}


async def load_garage_parts(
    db: AsyncSession,
    vehicle_id: int,
    repair_by_purchase_id: Dict[int, int],
) -> List[GaragePartOut]:
    """Собрать купленные запчасти для ТС из 3 источников (без дублей item_id):
    1) PurchaseItem.vehicle_id == vehicle_id (явная привязка позиции к этой машине);
    2) Purchase.vehicle_id == vehicle_id при условии PurchaseItem.vehicle_id IS NULL или == vehicle_id;
    3) VehicleRepair.purchase_id == Purchase.id при том же условии на PurchaseItem.vehicle_id.
    """
    linked_purchase_ids = list(repair_by_purchase_id.keys())
    purchase_cond = Purchase.vehicle_id == vehicle_id
    if linked_purchase_ids:
        purchase_cond = or_(purchase_cond, Purchase.id.in_(linked_purchase_ids))

    item_cond = or_(
        PurchaseItem.vehicle_id == vehicle_id,
        and_(
            purchase_cond,
            or_(PurchaseItem.vehicle_id.is_(None), PurchaseItem.vehicle_id == vehicle_id),
        ),
    )

    items = (
        await db.execute(
            select(PurchaseItem)
            .join(Purchase, Purchase.id == PurchaseItem.purchase_id)
            .options(
                selectinload(PurchaseItem.purchase),
                selectinload(PurchaseItem.product),
                selectinload(PurchaseItem.feo_category),
            )
            .where(item_cond)
            .order_by(PurchaseItem.purchase_id.desc(), PurchaseItem.id.asc())
        )
    ).scalars().all()
    if not items:
        return []

    product_ids = {it.product_id for it in items if it.product_id is not None}
    photo_product_ids: set[int] = set()
    if product_ids:
        photo_rows = (
            await db.execute(
                select(ProductPhoto.product_id).where(ProductPhoto.product_id.in_(product_ids))
            )
        ).scalars().all()
        photo_product_ids = set(photo_rows)

    parts: List[GaragePartOut] = []
    seen_item_ids: set[int] = set()
    for item in items:
        if item.id in seen_item_ids:
            continue
        seen_item_ids.add(item.id)
        purchase = item.purchase
        product = item.product

        raw_unit = item.final_unit_price if item.final_unit_price is not None else item.unit_price
        unit_price = round(float(raw_unit), 2) if raw_unit is not None else None
        raw_total = item.final_total if item.final_total is not None else item.total_price
        if raw_total is not None:
            total_price = round(float(raw_total), 2)
        elif unit_price is not None and item.quantity is not None:
            total_price = round(unit_price * float(item.quantity), 2)
        else:
            total_price = None

        photo_url: Optional[str] = None
        if item.product_id is not None and (
            item.product_id in photo_product_ids or (product is not None and has_photo(product))
        ):
            photo_url = f"/api/products/{item.product_id}/photo"
        elif product is not None and product.photo_url:
            photo_url = product.photo_url

        purchase_number: Optional[str] = None
        if purchase is not None:
            if purchase.purchase_number is not None:
                purchase_number = str(purchase.purchase_number)
            else:
                purchase_number = purchase.order_number or purchase.registry_number

        purchase_date = None
        if purchase is not None:
            purchase_date = (
                purchase.contract_date
                or purchase.order_date
                or purchase.procurement_planned_date
                or purchase.delivery_date
            )

        category = (
            (product.category if product is not None and product.category else None)
            or (item.feo_category.name if item.feo_category is not None else None)
            or item.item_type
        )

        parts.append(
            GaragePartOut(
                item_id=item.id,
                purchase_id=item.purchase_id,
                purchase_number=purchase_number,
                purchase_date=purchase_date,
                purchase_status=purchase.status if purchase is not None else None,
                purchase_subject=(purchase.subject or purchase.item_name) if purchase is not None else None,
                repair_id=repair_by_purchase_id.get(item.purchase_id),
                product_id=item.product_id,
                item_vehicle_id=item.vehicle_id,
                item_name=item.item_name,
                quantity=float(item.quantity) if item.quantity is not None else None,
                unit=item.unit,
                unit_price=unit_price,
                total_price=total_price,
                product_photo_url=photo_url,
                category=category,
            )
        )
    return parts


async def build_vehicle_garage_payload(db: AsyncSession, vehicle: Vehicle) -> VehicleGarageOut:
    """Собрать полную сводку 3D-гаража для указанного ТС."""
    org_map = await fetch_org_names(db, [vehicle.owner_org_id, vehicle.assigned_org_id])
    img_payload = resolve_vehicle_model_image_payload(
        brand=vehicle.brand, model=vehicle.model, props=vehicle.props
    )
    model_3d = resolve_vehicle_3d_model(
        vehicle,
        model_image_id=img_payload["model_image_id"],
        owner_org_name=org_map.get(vehicle.owner_org_id),
    )

    props = vehicle.props or {}
    raw_paint_color = props.get("paint_color")
    paint_color = (
        raw_paint_color if isinstance(raw_paint_color, str) and raw_paint_color else None
    )
    raw_finish = props.get("paint_finish")
    paint_finish = raw_finish if raw_finish in ("gloss", "metallic", "matte") else "gloss"

    custom_scan_id: Optional[int] = None
    custom_scan_title: Optional[str] = None
    effective_model_3d_url = model_3d["url"]
    raw_scan_id = props.get("custom_scan_id")
    if isinstance(raw_scan_id, int) and not isinstance(raw_scan_id, bool):
        scan = await db.get(Vehicle3DScan, raw_scan_id)
        if scan is not None:
            custom_scan_id = scan.id
            custom_scan_title = scan.title
            effective_model_3d_url = f"/api/vehicle-library/scans/{scan.id}/file"

    vehicle_summary = VehicleGarageSummaryOut(
        id=vehicle.id,
        brand=vehicle.brand,
        model=vehicle.model,
        plate=vehicle.plate,
        vin=vehicle.vin,
        year_of_manufacture=vehicle.year_of_manufacture,
        color=vehicle.color,
        type=vehicle.type,
        body_type=vehicle.body_type,
        state=vehicle.state,
        current_odometer_km=vehicle.current_odometer_km,
        next_to_km=vehicle.next_to_km,
        last_to_mileage_km=vehicle.last_to_mileage_km,
        last_to_date=vehicle.last_to_date,
        tech_inspection_until=vehicle.tech_inspection_until,
        engine_power_hp=vehicle.engine_power_hp,
        engine_volume_l=vehicle.engine_volume_l,
        fuel_type=vehicle.fuel_type,
        owner_org_name=org_map.get(vehicle.owner_org_id),
        assigned_org_name=org_map.get(vehicle.assigned_org_id) if vehicle.assigned_org_id else None,
        model_image_url=img_payload["model_image_url"],
        model_3d_id=model_3d["id"],
        model_3d_url=effective_model_3d_url,
        model_3d_label=model_3d["label"],
        model_3d_category=model_3d["category"],
        model_3d_is_override=model_3d["is_override"],
        paint_color=paint_color,
        paint_finish=paint_finish,
        custom_scan_id=custom_scan_id,
        custom_scan_title=custom_scan_title,
    )

    repair_rows = (
        await db.execute(
            select(VehicleRepair)
            .options(selectinload(VehicleRepair.attachments))
            .where(VehicleRepair.vehicle_id == vehicle.id)
            .order_by(VehicleRepair.date.desc(), VehicleRepair.id.desc())
        )
    ).scalars().all()

    repairs_out: List[GarageRepairOut] = []
    repair_by_purchase_id: Dict[int, int] = {}
    for rep in repair_rows:
        if rep.purchase_id is not None and rep.purchase_id not in repair_by_purchase_id:
            repair_by_purchase_id[rep.purchase_id] = rep.id
        sorted_atts = sorted(
            rep.attachments or [],
            key=lambda a: (a.uploaded_at.timestamp() if a.uploaded_at else 0.0, a.id),
            reverse=True,
        )
        attachments_out = [
            GarageRepairAttachmentOut(
                id=att.id,
                kind=att.kind,
                filename=att.name,
                mime_type=att.mime,
                file_size=att.size,
                created_at=att.uploaded_at,
                download_url=f"/api/repair-attachments/{att.id}/download",
            )
            for att in sorted_atts
        ]
        repairs_out.append(
            GarageRepairOut(
                id=rep.id,
                vehicle_id=rep.vehicle_id,
                date=rep.date,
                description=rep.description,
                cost_amount=round(float(rep.cost_amount), 2) if rep.cost_amount is not None else None,
                performed_by_name=rep.performed_by_name,
                mileage_at_repair=rep.mileage_at_repair,
                status=rep.status,
                purchase_id=rep.purchase_id,
                attachments_count=len(attachments_out),
                attachments=attachments_out,
                created_at=rep.created_at,
            )
        )

    parts_out = await load_garage_parts(db, vehicle.id, repair_by_purchase_id)

    defect_rows = (
        await db.execute(
            select(VehicleBodyDefect)
            .options(selectinload(VehicleBodyDefect.created_by))
            .where(VehicleBodyDefect.vehicle_id == vehicle.id)
            .order_by(VehicleBodyDefect.created_at.desc(), VehicleBodyDefect.id.desc())
        )
    ).scalars().all()
    defects_out = [defect_to_out(d) for d in defect_rows]

    km_to_next_to: Optional[int] = None
    if vehicle.next_to_km is not None and vehicle.current_odometer_km is not None:
        km_to_next_to = int(vehicle.next_to_km - vehicle.current_odometer_km)

    summary = GarageSummaryMetricsOut(
        repairs_count=len(repairs_out),
        repairs_total_cost=round(sum((r.cost_amount or 0.0) for r in repairs_out), 2),
        parts_count=len(parts_out),
        parts_total_cost=round(sum((p.total_price or 0.0) for p in parts_out), 2),
        defects_open_count=sum(1 for d in defects_out if d.status != "resolved"),
        defects_total_count=len(defects_out),
        km_to_next_to=km_to_next_to,
    )

    return VehicleGarageOut(
        vehicle=vehicle_summary,
        catalog_3d=[Vehicle3DModelOut(**item) for item in get_vehicle_3d_catalog()],
        repairs=repairs_out,
        parts=parts_out,
        defects=defects_out,
        summary=summary,
        custom_scan_id=custom_scan_id,
        custom_scan_title=custom_scan_title,
    )
