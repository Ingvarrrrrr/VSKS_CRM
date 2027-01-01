"""Роутер 3D-гаража автомобиля: сводка, выбор 3D-модели и CRUD 3D-пинов дефектов."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.auth.jwt import get_org_filter
from app.auth.permissions import require_action, require_tab
from app.database import get_db
from app.models.purchase_item import PurchaseItem
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.vehicle_body_defect import VehicleBodyDefect
from app.models.vehicle_library import Vehicle3DScan
from app.models.vehicle_repair import VehicleRepair
from app.schemas.vehicle_garage import (
    GarageApplyScanIn,
    GarageApplyScanOut,
    GarageDefectCreate,
    GarageDefectOut,
    GarageDefectPatch,
    GarageLinkPurchaseIn,
    GarageLinkPurchaseOut,
    GarageLinkablePurchaseOut,
    GarageModelOut,
    GarageModelUpdate,
    GaragePaintOut,
    GaragePaintUpdate,
    VehicleGarageOut,
)
from app.services.vehicle_3d_models import VEHICLE_3D_BY_ID, resolve_vehicle_3d_model
from app.services.vehicle_garage_links import (
    link_purchase_to_vehicle,
    search_linkable_purchases,
    unlink_purchase_from_vehicle,
)
from app.services.vehicle_garage_service import (
    build_vehicle_garage_payload,
    defect_to_out,
    fetch_org_names,
)
from app.services.vehicle_model_images import resolve_vehicle_model_image_payload

router = APIRouter(prefix="/api/vehicles", tags=["vehicles"])

VALID_DEFECT_SEVERITIES = {"low", "medium", "high", "critical"}
VALID_DEFECT_STATUSES = {"open", "in_progress", "resolved"}


def _check_vehicle_visibility(vehicle: Vehicle, user: User) -> None:
    if user.role == "superadmin":
        return
    org_ids = get_org_filter(user)
    if org_ids is None:
        return
    vehicle_orgs = {vehicle.owner_org_id}
    if vehicle.assigned_org_id:
        vehicle_orgs.add(vehicle.assigned_org_id)
    if not vehicle_orgs.intersection(org_ids):
        raise HTTPException(status_code=403, detail="Нет доступа к этому ТС")


async def _get_vehicle_or_404(db: AsyncSession, vehicle_id: int) -> Vehicle:
    vehicle = await db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="ТС не найдено")
    return vehicle


def _validate_defect_enums(severity: Optional[str], status: Optional[str]) -> None:
    if severity is not None and severity not in VALID_DEFECT_SEVERITIES:
        raise HTTPException(
            status_code=422,
            detail=f"Недопустимая важность: {severity}. Допустимые: {sorted(VALID_DEFECT_SEVERITIES)}",
        )
    if status is not None and status not in VALID_DEFECT_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Недопустимый статус: {status}. Допустимые: {sorted(VALID_DEFECT_STATUSES)}",
        )


async def _validate_defect_links(
    db: AsyncSession,
    vehicle_id: int,
    linked_repair_id: Optional[int],
    linked_purchase_item_id: Optional[int],
) -> None:
    if linked_repair_id is not None:
        repair = await db.get(VehicleRepair, linked_repair_id)
        if repair is None or repair.vehicle_id != vehicle_id:
            raise HTTPException(
                status_code=422,
                detail=f"Ремонт {linked_repair_id} не найден или не относится к этому ТС",
            )
    if linked_purchase_item_id is not None:
        item = await db.get(PurchaseItem, linked_purchase_item_id)
        if item is None:
            raise HTTPException(
                status_code=422,
                detail=f"Позиция закупки {linked_purchase_item_id} не найдена",
            )


@router.get("/{vehicle_id}/garage", response_model=VehicleGarageOut)
async def get_vehicle_garage(
    vehicle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicles/{vehicle_id}/garage — полная сводка для 3D-гаража."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)
    return await build_vehicle_garage_payload(db, vehicle)


@router.patch("/{vehicle_id}/garage/model", response_model=GarageModelOut)
async def update_vehicle_garage_model(
    vehicle_id: int,
    body: GarageModelUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """PATCH /api/vehicles/{vehicle_id}/garage/model — переопределить 3D-модель (или сбросить)."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)

    props = dict(vehicle.props or {})
    if body.model_3d_id:
        model_id = body.model_3d_id.strip()
        if model_id not in VEHICLE_3D_BY_ID:
            raise HTTPException(status_code=422, detail=f"Неизвестная 3D-модель: {model_id}")
        props["model_3d_id"] = model_id
    else:
        props.pop("model_3d_id", None)

    vehicle.props = props
    flag_modified(vehicle, "props")
    await db.commit()
    await db.refresh(vehicle)

    org_map = await fetch_org_names(db, [vehicle.owner_org_id])
    img_payload = resolve_vehicle_model_image_payload(
        brand=vehicle.brand, model=vehicle.model, props=vehicle.props
    )
    resolved = resolve_vehicle_3d_model(
        vehicle,
        model_image_id=img_payload["model_image_id"],
        owner_org_name=org_map.get(vehicle.owner_org_id),
    )
    return GarageModelOut(
        model_3d_id=resolved["id"],
        model_3d_url=resolved["url"],
        model_3d_label=resolved["label"],
        model_3d_category=resolved["category"],
        model_3d_is_override=resolved["is_override"],
    )


@router.patch("/{vehicle_id}/garage/paint", response_model=GaragePaintOut)
async def update_vehicle_garage_paint(
    vehicle_id: int,
    body: GaragePaintUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """PATCH /api/vehicles/{vehicle_id}/garage/paint — сохранить покраску и финиш кузова."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)

    props = dict(vehicle.props or {})
    if body.paint_color:
        props["paint_color"] = body.paint_color
    else:
        props.pop("paint_color", None)
    props["paint_finish"] = body.paint_finish

    vehicle.props = props
    flag_modified(vehicle, "props")
    await db.commit()
    await db.refresh(vehicle)

    return GaragePaintOut(
        paint_color=props.get("paint_color"),
        paint_finish=props.get("paint_finish", "gloss"),
    )


@router.post("/{vehicle_id}/garage/defects", response_model=GarageDefectOut, status_code=201)
async def create_vehicle_garage_defect(
    vehicle_id: int,
    body: GarageDefectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicles/{vehicle_id}/garage/defects — создать 3D-пин дефекта."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)
    _validate_defect_enums(body.severity, body.status)
    await _validate_defect_links(
        db, vehicle_id, body.linked_repair_id, body.linked_purchase_item_id
    )

    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Название дефекта не может быть пустым")

    defect = VehicleBodyDefect(
        vehicle_id=vehicle_id,
        title=title,
        comment=body.comment,
        zone=body.zone.strip() if body.zone else None,
        severity=body.severity,
        status=body.status,
        pos_x=body.pos_x,
        pos_y=body.pos_y,
        pos_z=body.pos_z,
        normal_x=body.normal_x,
        normal_y=body.normal_y,
        normal_z=body.normal_z,
        linked_repair_id=body.linked_repair_id,
        linked_purchase_item_id=body.linked_purchase_item_id,
        created_by_id=current_user.id,
    )
    db.add(defect)
    await db.commit()
    await db.refresh(defect)
    return defect_to_out(defect)


@router.patch("/{vehicle_id}/garage/defects/{defect_id}", response_model=GarageDefectOut)
async def update_vehicle_garage_defect(
    vehicle_id: int,
    defect_id: int,
    body: GarageDefectPatch,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """PATCH /api/vehicles/{vehicle_id}/garage/defects/{defect_id} — обновить дефект."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)

    defect = await db.get(VehicleBodyDefect, defect_id)
    if defect is None or defect.vehicle_id != vehicle_id:
        raise HTTPException(status_code=404, detail="Дефект не найден")

    data = body.model_dump(exclude_unset=True)
    _validate_defect_enums(data.get("severity"), data.get("status"))
    await _validate_defect_links(
        db,
        vehicle_id,
        data.get("linked_repair_id") if "linked_repair_id" in data else None,
        data.get("linked_purchase_item_id") if "linked_purchase_item_id" in data else None,
    )

    if "title" in data:
        cleaned = (data["title"] or "").strip()
        if not cleaned:
            raise HTTPException(status_code=422, detail="Название дефекта не может быть пустым")
        data["title"] = cleaned
    if "zone" in data and data["zone"] is not None:
        data["zone"] = data["zone"].strip() or None

    for field, val in data.items():
        setattr(defect, field, val)

    await db.commit()
    await db.refresh(defect)
    return defect_to_out(defect)


@router.delete("/{vehicle_id}/garage/defects/{defect_id}", status_code=204)
async def delete_vehicle_garage_defect(
    vehicle_id: int,
    defect_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """DELETE /api/vehicles/{vehicle_id}/garage/defects/{defect_id} — удалить дефект."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)

    defect = await db.get(VehicleBodyDefect, defect_id)
    if defect is None or defect.vehicle_id != vehicle_id:
        raise HTTPException(status_code=404, detail="Дефект не найден")

    await db.delete(defect)
    await db.commit()
    return None


@router.get("/{vehicle_id}/garage/linkable-purchases", response_model=List[GarageLinkablePurchaseOut])
async def get_vehicle_garage_linkable_purchases(
    vehicle_id: int,
    q: str = Query(default=""),
    limit: int = Query(default=30, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicles/{vehicle_id}/garage/linkable-purchases — поиск закупок для привязки."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)
    return await search_linkable_purchases(db, q=q, limit=limit)


@router.post("/{vehicle_id}/garage/link-purchase", response_model=GarageLinkPurchaseOut)
async def post_vehicle_garage_link_purchase(
    vehicle_id: int,
    body: GarageLinkPurchaseIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicles/{vehicle_id}/garage/link-purchase — привязать закупку к ТС/ремонту."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)
    return await link_purchase_to_vehicle(
        db,
        vehicle=vehicle,
        body=body,
        current_user=current_user,
    )


@router.delete("/{vehicle_id}/garage/unlink-purchase/{purchase_id}")
async def delete_vehicle_garage_unlink_purchase(
    vehicle_id: int,
    purchase_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """DELETE /api/vehicles/{vehicle_id}/garage/unlink-purchase/{purchase_id} — отвязать закупку от ТС."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)
    return await unlink_purchase_from_vehicle(
        db,
        vehicle_id=vehicle_id,
        purchase_id=purchase_id,
    )


@router.post("/{vehicle_id}/garage/apply-scan", response_model=GarageApplyScanOut)
async def apply_vehicle_garage_scan(
    vehicle_id: int,
    body: GarageApplyScanIn,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicles/{vehicle_id}/garage/apply-scan — применить (или сбросить) 3D-скан из библиотеки."""
    vehicle = await _get_vehicle_or_404(db, vehicle_id)
    _check_vehicle_visibility(vehicle, current_user)

    props = dict(vehicle.props or {})
    custom_scan_id: Optional[int] = None
    custom_scan_title: Optional[str] = None
    model_3d_url: str

    if body.scan_id is not None:
        scan = await db.get(Vehicle3DScan, body.scan_id)
        if scan is None:
            raise HTTPException(status_code=404, detail="3D-скан не найден в библиотеке")
        props["custom_scan_id"] = scan.id
        custom_scan_id = scan.id
        custom_scan_title = scan.title
        model_3d_url = f"/api/vehicle-library/scans/{scan.id}/file"
    else:
        props.pop("custom_scan_id", None)
        org_map = await fetch_org_names(db, [vehicle.owner_org_id])
        img_payload = resolve_vehicle_model_image_payload(
            brand=vehicle.brand, model=vehicle.model, props=vehicle.props
        )
        resolved = resolve_vehicle_3d_model(
            vehicle,
            model_image_id=img_payload["model_image_id"],
            owner_org_name=org_map.get(vehicle.owner_org_id),
        )
        model_3d_url = resolved["url"]

    vehicle.props = props
    flag_modified(vehicle, "props")
    await db.commit()
    await db.refresh(vehicle)

    return GarageApplyScanOut(
        ok=True,
        custom_scan_id=custom_scan_id,
        custom_scan_title=custom_scan_title,
        model_3d_url=model_3d_url,
    )
