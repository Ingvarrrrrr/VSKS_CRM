"""Роутер модуля «Общая библиотека автомобилей» (/api/vehicle-library)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_org_filter
from app.auth.permissions import require_action, require_tab
from app.database import get_db
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.vehicle_library import Vehicle3DScan, VehicleManual, VehicleRepairGuide
from app.schemas.vehicle_library import (
    DemoMazdaOut,
    RepairGuideCreate,
    RepairGuideListOut,
    RepairGuideOut,
    VehicleLibraryForVehicleOut,
    VehicleLibraryModelCreate,
    VehicleLibraryModelDetail,
    VehicleLibraryModelListOut,
    VehicleManualOut,
    VehicleManualSearchOut,
    VehicleScanOut,
)
from app.services.vehicle_library_service import (
    check_library_delete_permission,
    cleanup_orphan_disk_file,
    create_repair_guide,
    get_library_model_detail,
    get_or_create_library_model,
    get_or_seed_demo_mazda,
    list_library_models,
    list_repair_guides,
    match_library_for_vehicle,
    resolve_stored_file,
    search_manual_pages,
    upload_manual_file,
    upload_scan_file,
)

router = APIRouter(prefix="/api/vehicle-library", tags=["vehicle-library"])

_SCAN_MEDIA_TYPES = {
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".obj": "text/plain; charset=utf-8",
}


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


@router.get("/models", response_model=VehicleLibraryModelListOut)
async def get_library_models(
    q: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/models — список моделей общей библиотеки (глобально по всем организациям)."""
    items = await list_library_models(db, q=q)
    return VehicleLibraryModelListOut(items=items)


@router.post("/models", response_model=VehicleLibraryModelDetail, status_code=201)
async def create_or_get_library_model(
    body: VehicleLibraryModelCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicle-library/models — найти по normalized_key или создать модель в библиотеке."""
    return await get_or_create_library_model(
        db,
        brand=body.brand,
        model=body.model,
        generation=body.generation,
        body_type=body.body_type,
        user=current_user,
    )


@router.get("/for-vehicle/{vehicle_id}", response_model=VehicleLibraryForVehicleOut)
async def get_library_for_vehicle(
    vehicle_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/for-vehicle/{vehicle_id} — автоподбор материалов библиотеки для ТС."""
    vehicle = await db.get(Vehicle, vehicle_id)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="ТС не найдено")
    _check_vehicle_visibility(vehicle, current_user)

    matched, suggestions, total_count = await match_library_for_vehicle(
        db,
        brand=vehicle.brand,
        model=vehicle.model,
    )
    return VehicleLibraryForVehicleOut(
        vehicle_brand=vehicle.brand,
        vehicle_model=vehicle.model,
        matched_model=matched,
        suggestions=suggestions,
        all_models_count=total_count,
    )


@router.get("/models/{library_model_id}", response_model=VehicleLibraryModelDetail)
async def get_library_model(
    library_model_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/models/{library_model_id} — карточка модели с мануалами и сканами."""
    detail = await get_library_model_detail(db, library_model_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Модель в библиотеке не найдена")
    return detail


@router.post("/models/{library_model_id}/manuals", response_model=VehicleManualOut, status_code=201)
async def post_library_manual(
    library_model_id: int,
    title: str = Form(...),
    manual_type: str = Form(default="owner"),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicle-library/models/{library_model_id}/manuals — загрузить PDF-руководство."""
    return await upload_manual_file(
        db,
        library_model_id=library_model_id,
        title=title,
        manual_type=manual_type,
        file=file,
        user=current_user,
    )


@router.get("/manuals/search", response_model=VehicleManualSearchOut)
async def search_library_manuals(
    library_model_id: Optional[int] = Query(default=None),
    q: str = Query(default=""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/manuals/search — полнотекстовый ILIKE-поиск по страницам PDF."""
    hits = await search_manual_pages(db, q=q, library_model_id=library_model_id, limit=20)
    return VehicleManualSearchOut(items=hits)


@router.get("/manuals/{manual_id}/download")
async def download_library_manual(
    manual_id: int,
    download: int = Query(default=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/manuals/{manual_id}/download — открыть или скачать PDF."""
    manual = await db.get(VehicleManual, manual_id)
    if manual is None:
        raise HTTPException(status_code=404, detail="Руководство не найдено")
    disk_path = resolve_stored_file(manual.stored_path)
    if disk_path is None:
        raise HTTPException(status_code=404, detail="Файл руководства не найден на диске")
    disposition = "attachment" if download else "inline"
    return FileResponse(
        path=str(disk_path),
        media_type="application/pdf",
        filename=manual.file_name,
        content_disposition_type=disposition,
    )


@router.delete("/manuals/{manual_id}")
async def delete_library_manual(
    manual_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """DELETE /api/vehicle-library/manuals/{manual_id} — удалить руководство (автор, его орг или админ)."""
    manual = await db.get(VehicleManual, manual_id)
    if manual is None:
        raise HTTPException(status_code=404, detail="Руководство не найдено")
    check_library_delete_permission(manual.uploaded_by_user_id, manual.uploaded_by_org_id, current_user)
    stored_path = manual.stored_path
    await cleanup_orphan_disk_file(db, VehicleManual, stored_path, manual.id)
    await db.delete(manual)
    await db.commit()
    return {"ok": True}


@router.post("/models/{library_model_id}/scans", response_model=VehicleScanOut, status_code=201)
async def post_library_scan(
    library_model_id: int,
    title: str = Form(...),
    scan_scope: str = Form(default="exterior"),
    source_app: str = Form(default=""),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicle-library/models/{library_model_id}/scans — загрузить 3D-скан (.glb/.gltf/.obj)."""
    return await upload_scan_file(
        db,
        library_model_id=library_model_id,
        title=title,
        scan_scope=scan_scope,
        source_app=source_app,
        file=file,
        user=current_user,
    )


@router.get("/scans/{scan_id}/file")
async def get_library_scan_file(
    scan_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/scans/{scan_id}/file — отдать 3D-скан для просмотра в Three.js."""
    scan = await db.get(Vehicle3DScan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="3D-скан не найден")
    disk_path = resolve_stored_file(scan.stored_path)
    if disk_path is None:
        raise HTTPException(status_code=404, detail="Файл 3D-скана не найден на диске")
    ext = Path(scan.stored_path).suffix.lower()
    media_type = _SCAN_MEDIA_TYPES.get(ext, "model/gltf-binary")
    return FileResponse(
        path=str(disk_path),
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=604800"},
    )


@router.delete("/scans/{scan_id}")
async def delete_library_scan(
    scan_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """DELETE /api/vehicle-library/scans/{scan_id} — удалить 3D-скан (автор, его орг или админ)."""
    scan = await db.get(Vehicle3DScan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="3D-скан не найден")
    check_library_delete_permission(scan.uploaded_by_user_id, scan.uploaded_by_org_id, current_user)
    stored_path = scan.stored_path
    await cleanup_orphan_disk_file(db, Vehicle3DScan, stored_path, scan.id)
    await db.delete(scan)
    await db.commit()
    return {"ok": True}


@router.get("/demo-mazda", response_model=DemoMazdaOut)
async def get_demo_mazda_library(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/demo-mazda — демо 2005 Mazda MX-5 Miata (NB) и 4 пошаговых 3D-ремонта."""
    return await get_or_seed_demo_mazda(db)


@router.get("/models/{library_model_id}/guides", response_model=RepairGuideListOut)
async def get_library_model_guides(
    library_model_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """GET /api/vehicle-library/models/{library_model_id}/guides — список пошаговых 3D-ремонтов модели."""
    items = await list_repair_guides(db, library_model_id)
    return RepairGuideListOut(items=items)


@router.post("/models/{library_model_id}/guides", response_model=RepairGuideOut, status_code=201)
async def post_library_model_guide(
    library_model_id: int,
    body: RepairGuideCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_action("vehicle.edit")),
):
    """POST /api/vehicle-library/models/{library_model_id}/guides — создать пошаговый 3D-ремонт."""
    return await create_repair_guide(
        db,
        library_model_id=library_model_id,
        payload=body,
        user=current_user,
    )


@router.delete("/guides/{guide_id}")
async def delete_library_guide(
    guide_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_tab("vehicles")),
):
    """DELETE /api/vehicle-library/guides/{guide_id} — удалить пошаговый 3D-ремонт (автор, орг или админ)."""
    guide = await db.get(VehicleRepairGuide, guide_id)
    if guide is None:
        raise HTTPException(status_code=404, detail="Пошаговый ремонт не найден")
    check_library_delete_permission(guide.created_by_user_id, guide.created_by_org_id, current_user)
    await db.delete(guide)
    await db.commit()
    return {"ok": True}
