"""Сервисный слой модуля «Общая библиотека автомобилей» (модели БД, поиск, загрузка)."""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import User
from app.models.vehicle_library import (
    Vehicle3DScan,
    VehicleLibraryModel,
    VehicleManual,
    VehicleManualPage,
    VehicleRepairGuide,
)
from app.schemas.vehicle_library import (
    DemoMazdaOut,
    RepairGuideCreate,
    RepairGuideOut,
    VehicleLibraryModelDetail,
    VehicleLibraryModelSummary,
    VehicleManualOut,
    VehicleManualSearchHit,
    VehicleScanOut,
)
from app.services.vehicle_repair_guides_seed import (
    MAZDA_NB_GUIDES,
    UAZ_PATRIOT_GUIDES,
    create_repair_guide,
    guide_to_out,
    list_repair_guides,
    seed_demo_mazda_model,
    seed_guides_for_model,
)
from app.services.vehicle_library_storage import (
    ALLOWED_SCAN_EXTS,
    MAX_MANUAL_SIZE,
    MAX_SCAN_SIZE,
    check_library_delete_permission,
    cleanup_orphan_disk_file,
    extract_pdf_pages,
    make_search_snippet,
    manual_to_out,
    model_to_detail,
    read_upload_limited,
    resolve_stored_file,
    resolve_user_org_context,
    sanitize_display_filename,
    scan_to_out,
    try_compress_glb_with_cli,
    validate_scan_bytes,
    write_dedup_file,
)

logger = logging.getLogger(__name__)

VALID_MANUAL_TYPES = {"owner", "repair", "wiring", "parts", "other"}
VALID_SCAN_SCOPES = {"exterior", "engine_bay", "underbody", "interior", "part"}


def _model_detail_with_guides(row: VehicleLibraryModel) -> VehicleLibraryModelDetail:
    detail = model_to_detail(row)
    guides = sorted(getattr(row, "guides", None) or [], key=lambda x: (x.created_at, x.id))
    detail.guides = [guide_to_out(g) for g in guides]
    return detail


def normalize_key_part(text: Optional[str]) -> str:
    """Нормализовать часть ключа модели (бренд/модель/поколение)."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-zа-яё0-9]+", " ", (text or "").casefold())).strip()


def build_normalized_key(brand: str, model: str, generation: Optional[str] = None) -> str:
    """Построить канонический ключ модели для дедупликации."""
    parts = [normalize_key_part(brand), normalize_key_part(model)]
    gen = normalize_key_part(generation)
    if gen:
        parts.append(gen)
    return "|".join(parts)[:260]


async def list_library_models(db: AsyncSession, q: str = "") -> List[VehicleLibraryModelSummary]:
    """Вернуть список всех моделей библиотеки (глобально по всем организациям)."""
    stmt = select(VehicleLibraryModel)
    cleaned = (q or "").strip()
    if cleaned:
        like = f"%{cleaned}%"
        norm_q = normalize_key_part(cleaned)
        conds = [
            VehicleLibraryModel.brand.ilike(like),
            VehicleLibraryModel.model.ilike(like),
            VehicleLibraryModel.generation.ilike(like),
            VehicleLibraryModel.body_type.ilike(like),
        ]
        if norm_q:
            conds.append(VehicleLibraryModel.normalized_key.ilike(f"%{norm_q}%"))
        stmt = stmt.where(or_(*conds))

    models = (
        await db.execute(stmt.order_by(VehicleLibraryModel.brand.asc(), VehicleLibraryModel.model.asc()))
    ).scalars().all()
    if not models:
        return []

    ids = [m.id for m in models]
    man_counts: Dict[int, int] = dict(
        (
            await db.execute(
                select(VehicleManual.library_model_id, func.count(VehicleManual.id))
                .where(VehicleManual.library_model_id.in_(ids))
                .group_by(VehicleManual.library_model_id)
            )
        ).all()
    )
    scan_counts: Dict[int, int] = dict(
        (
            await db.execute(
                select(Vehicle3DScan.library_model_id, func.count(Vehicle3DScan.id))
                .where(Vehicle3DScan.library_model_id.in_(ids))
                .group_by(Vehicle3DScan.library_model_id)
            )
        ).all()
    )
    guide_counts: Dict[int, int] = dict(
        (
            await db.execute(
                select(VehicleRepairGuide.library_model_id, func.count(VehicleRepairGuide.id))
                .where(VehicleRepairGuide.library_model_id.in_(ids))
                .group_by(VehicleRepairGuide.library_model_id)
            )
        ).all()
    )

    return [
        VehicleLibraryModelSummary(
            id=m.id,
            brand=m.brand,
            model=m.model,
            generation=m.generation,
            body_type=m.body_type,
            manuals_count=int(man_counts.get(m.id, 0)),
            scans_count=int(scan_counts.get(m.id, 0)),
            guides_count=int(guide_counts.get(m.id, 0)),
            created_by_org_name=m.created_by_org_name,
            created_at=m.created_at,
        )
        for m in models
    ]


async def get_library_model_detail(
    db: AsyncSession, library_model_id: int
) -> Optional[VehicleLibraryModelDetail]:
    row = (
        await db.execute(
            select(VehicleLibraryModel)
            .options(
                selectinload(VehicleLibraryModel.manuals),
                selectinload(VehicleLibraryModel.scans),
                selectinload(VehicleLibraryModel.guides),
            )
            .where(VehicleLibraryModel.id == library_model_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return _model_detail_with_guides(row)


async def get_or_create_library_model(
    db: AsyncSession,
    *,
    brand: str,
    model: str,
    generation: Optional[str],
    body_type: Optional[str],
    user: User,
) -> VehicleLibraryModelDetail:
    brand_clean = brand.strip()
    model_clean = model.strip()
    if not brand_clean or not model_clean:
        raise HTTPException(status_code=422, detail="Марка и модель обязательны")
    gen_clean = (generation or "").strip() or None
    body_clean = (body_type or "").strip() or None

    norm_key = build_normalized_key(brand_clean, model_clean, gen_clean)
    existing = (
        await db.execute(
            select(VehicleLibraryModel)
            .options(
                selectinload(VehicleLibraryModel.manuals),
                selectinload(VehicleLibraryModel.scans),
                selectinload(VehicleLibraryModel.guides),
            )
            .where(VehicleLibraryModel.normalized_key == norm_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _model_detail_with_guides(existing)

    org_id, org_name = await resolve_user_org_context(db, user)
    created = VehicleLibraryModel(
        brand=brand_clean[:100],
        model=model_clean[:150],
        generation=gen_clean[:100] if gen_clean else None,
        normalized_key=norm_key,
        body_type=body_clean[:100] if body_clean else None,
        created_by_user_id=user.id,
        created_by_org_id=org_id,
        created_by_org_name=org_name,
    )
    db.add(created)
    await db.flush()
    b_low, m_low = normalize_key_part(brand_clean), normalize_key_part(model_clean)
    if b_low in ("уаз", "uaz") and ("патриот" in m_low or "patriot" in m_low):
        await seed_guides_for_model(db, created.id, UAZ_PATRIOT_GUIDES)
    elif "mazda" in b_low and ("mx 5" in m_low or "miata" in m_low):
        await seed_guides_for_model(db, created.id, MAZDA_NB_GUIDES)
    await db.commit()
    return await get_library_model_detail(db, created.id)  # type: ignore[return-value]


async def match_library_for_vehicle(
    db: AsyncSession,
    *,
    brand: Optional[str],
    model: Optional[str],
) -> Tuple[Optional[VehicleLibraryModelDetail], List[VehicleLibraryModelSummary], int]:
    """Автоподбор модели библиотеки для ТС + похожие варианты."""
    all_summaries = await list_library_models(db)
    total_count = len(all_summaries)
    if not all_summaries:
        return None, [], 0

    v_brand = normalize_key_part(brand)
    v_model = normalize_key_part(model)

    matched_id: Optional[int] = None
    if v_brand and v_model:
        for item in all_summaries:
            if normalize_key_part(item.brand) == v_brand and normalize_key_part(item.model) == v_model:
                matched_id = item.id
                break
        if matched_id is None:
            for item in all_summaries:
                ib = normalize_key_part(item.brand)
                im = normalize_key_part(item.model)
                if (v_brand in ib or ib in v_brand) and (v_model in im or im in v_model):
                    matched_id = item.id
                    break

    matched_detail = (
        await get_library_model_detail(db, matched_id) if matched_id is not None else None
    )

    suggestions: List[VehicleLibraryModelSummary] = []
    other_items = [s for s in all_summaries if s.id != matched_id]
    if v_brand or v_model:
        for item in other_items:
            ib = normalize_key_part(item.brand)
            im = normalize_key_part(item.model)
            if (v_brand and (v_brand in ib or ib in v_brand)) or (
                v_model and (v_model in im or im in v_model)
            ):
                suggestions.append(item)
    if len(suggestions) < 8:
        seen = {s.id for s in suggestions}
        for item in sorted(other_items, key=lambda x: (x.manuals_count + x.scans_count), reverse=True):
            if item.id not in seen:
                suggestions.append(item)
                seen.add(item.id)
            if len(suggestions) >= 8:
                break

    return matched_detail, suggestions[:10], total_count


async def upload_manual_file(
    db: AsyncSession,
    *,
    library_model_id: int,
    title: str,
    manual_type: str,
    file: UploadFile,
    user: User,
) -> VehicleManualOut:
    """Проверить и сохранить PDF-руководство + проиндексировать текст страниц."""
    if manual_type not in VALID_MANUAL_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Недопустимый тип руководства: {manual_type}. Допустимые: {sorted(VALID_MANUAL_TYPES)}",
        )
    clean_title = (title or "").strip()
    if not clean_title:
        raise HTTPException(status_code=422, detail="Название руководства не может быть пустым")

    if await db.get(VehicleLibraryModel, library_model_id) is None:
        raise HTTPException(status_code=404, detail="Модель в библиотеке не найдена")

    display_name = sanitize_display_filename(file.filename, "manual.pdf")
    if not display_name.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Допускаются только PDF-файлы (.pdf)")

    content = await read_upload_limited(file, MAX_MANUAL_SIZE, "PDF-файл")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Файл не является корректным PDF (неверные магические байты)")

    sha256 = hashlib.sha256(content).hexdigest()
    rel_path = write_dedup_file("manuals", f"{sha256}.pdf", content)
    page_count, pages = extract_pdf_pages(content)
    org_id, org_name = await resolve_user_org_context(db, user)

    manual = VehicleManual(
        library_model_id=library_model_id,
        title=clean_title[:255],
        manual_type=manual_type,
        file_name=display_name,
        stored_path=rel_path,
        file_size=len(content),
        sha256=sha256,
        page_count=page_count,
        uploaded_by_user_id=user.id,
        uploaded_by_org_id=org_id,
        uploaded_by_org_name=org_name,
    )
    db.add(manual)
    await db.flush()

    if pages:
        db.add_all(
            [
                VehicleManualPage(manual_id=manual.id, page_number=page_num, text_content=page_text)
                for page_num, page_text in pages
            ]
        )

    await db.commit()
    await db.refresh(manual)
    return manual_to_out(manual)


async def upload_scan_file(
    db: AsyncSession,
    *,
    library_model_id: int,
    title: str,
    scan_scope: str,
    source_app: str,
    file: UploadFile,
    user: User,
) -> VehicleScanOut:
    """Проверить и сохранить 3D-скан (.glb/.gltf/.obj)."""
    if scan_scope not in VALID_SCAN_SCOPES:
        raise HTTPException(
            status_code=422,
            detail=f"Недопустимая область скана: {scan_scope}. Допустимые: {sorted(VALID_SCAN_SCOPES)}",
        )
    clean_title = (title or "").strip()
    if not clean_title:
        raise HTTPException(status_code=422, detail="Название 3D-скана не может быть пустым")

    if await db.get(VehicleLibraryModel, library_model_id) is None:
        raise HTTPException(status_code=404, detail="Модель в библиотеке не найдена")

    display_name = sanitize_display_filename(file.filename, "scan.glb")
    ext = Path(display_name).suffix.lower()
    if ext not in ALLOWED_SCAN_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Недопустимый формат 3D-скана: {ext or 'none'}. Разрешены: .glb, .gltf, .obj",
        )

    content = await read_upload_limited(file, MAX_SCAN_SIZE, "3D-скан")
    if not validate_scan_bytes(ext, content):
        raise HTTPException(status_code=400, detail=f"Содержимое файла не соответствует формату {ext}")

    original_size = len(content)
    is_draco = ext in (".glb", ".gltf") and (b"KHR_draco_mesh_compression" in content)
    stored_bytes = content
    if ext == ".glb" and not is_draco:
        stored_bytes, compressed_draco = try_compress_glb_with_cli(content)
        if compressed_draco:
            is_draco = True

    compressed_size = len(stored_bytes)
    sha256 = hashlib.sha256(stored_bytes).hexdigest()
    rel_path = write_dedup_file("scans", f"{sha256}{ext}", stored_bytes)
    org_id, org_name = await resolve_user_org_context(db, user)

    scan = Vehicle3DScan(
        library_model_id=library_model_id,
        title=clean_title[:255],
        scan_scope=scan_scope,
        source_app=(source_app or "").strip()[:60] or None,
        file_name=display_name,
        stored_path=rel_path,
        original_size=original_size,
        compressed_size=compressed_size,
        is_draco=is_draco,
        sha256=sha256,
        uploaded_by_user_id=user.id,
        uploaded_by_org_id=org_id,
        uploaded_by_org_name=org_name,
    )
    db.add(scan)
    await db.commit()
    await db.refresh(scan)
    return scan_to_out(scan)


async def search_manual_pages(
    db: AsyncSession,
    *,
    q: str,
    library_model_id: Optional[int] = None,
    limit: int = 20,
) -> List[VehicleManualSearchHit]:
    """Поиск по тексту проиндексированных страниц PDF-руководств."""
    cleaned = (q or "").strip()
    if not cleaned:
        return []

    stmt = (
        select(VehicleManualPage, VehicleManual.title)
        .join(VehicleManual, VehicleManual.id == VehicleManualPage.manual_id)
        .where(VehicleManualPage.text_content.ilike(f"%{cleaned}%"))
    )
    if library_model_id is not None:
        stmt = stmt.where(VehicleManual.library_model_id == library_model_id)

    rows = (
        await db.execute(
            stmt.order_by(VehicleManualPage.manual_id.asc(), VehicleManualPage.page_number.asc()).limit(limit)
        )
    ).all()

    return [
        VehicleManualSearchHit(
            manual_id=page.manual_id,
            manual_title=manual_title,
            page_number=page.page_number,
            snippet=make_search_snippet(page.text_content, cleaned),
        )
        for page, manual_title in rows
    ]


async def get_or_seed_demo_mazda(db: AsyncSession) -> DemoMazdaOut:
    """Идемпотентно создать/дополнить демо-модель 2005 Mazda MX-5 Miata (NB) и 4 её ремонта."""
    norm_key = build_normalized_key("Mazda", "MX-5 Miata", "NB (2005)")
    return await seed_demo_mazda_model(db, norm_key=norm_key, model_detail_loader=get_library_model_detail)
