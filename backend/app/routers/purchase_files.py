import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user
from app.auth.permissions import _has_key_in_any_org
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.schemas.schemas import PurchaseFileOut
from app.services.purchase_file_receipts import (
    find_receipt_for_purchase_file,
    linked_file_ids_and_names_for_receipt,
    load_receipt_meta_for_purchase,
    remove_receipt_from_acceptance_docs,
)
from app.services.purchase_files_bulk import (  # noqa: F401
    _store_purchase_file,
    run_bulk_upload_scan_archive,
)
from app.services.purchase_files_upload import (  # noqa: F401
    ALLOWED_MIME,
    DOC_FORMATS,
    FABRIKANT_OVERRIDE_TYPES,
    FILE_TYPES,
    FORMAT_RULES,
    FORMAT_RULE_EXEMPT_TYPES,
    MAX_FILE_SIZE,
    MULTI_FILE_TYPES,
    UPLOAD_DIR,
    process_single_file_upload,
)
from app.services.receipts_recompute import _recompute_from_receipts_core
from app.utils.safe_file_response import safe_file_response

router = APIRouter(prefix="/api/purchases", tags=["purchase-files"])


async def _check_upload_permission(purchase_id: int, current_user, db: AsyncSession) -> None:
    """403 unless user has purchase_files.upload action OR is a purchase member OR is an approver."""
    from app.models.purchase_event import PurchaseMember
    from app.models.purchase_approval import PurchaseApproval

    # 1. action key
    if await _has_key_in_any_org(current_user, db, 'purchase_files.upload'):
        return

    # 2. purchase member
    member = (await db.execute(
        select(PurchaseMember).where(
            PurchaseMember.purchase_id == purchase_id,
            PurchaseMember.user_id == current_user.id,
        )
    )).scalar_one_or_none()
    if member:
        return

    # 3. purchase approver
    approver = (await db.execute(
        select(PurchaseApproval).where(
            PurchaseApproval.purchase_id == purchase_id,
            PurchaseApproval.user_id == current_user.id,
        )
    )).scalar_one_or_none()
    if approver:
        return

    # 4. видимость закупки через общий контур (ПРАВИЛО №6: build_visibility_clause).
    from app.auth.visibility import build_visibility_clause

    clause = await build_visibility_clause(current_user, db, 'purchase')
    query = select(Purchase.id).where(Purchase.id == purchase_id)
    if clause is not None:
        query = query.where(clause)
    visible = (await db.execute(query)).scalar_one_or_none()
    if visible:
        return

    raise HTTPException(
        status_code=403,
        detail='Загрузка документов доступна участникам закупки, согласующим или по праву "Документы закупки — загрузка"',
    )


def _file_out(pf: PurchaseFile, receipt_meta: Optional[Dict[str, Any]] = None) -> PurchaseFileOut:
    uploaded_by_name = None
    if pf.uploaded_by:
        uploaded_by_name = pf.uploaded_by.full_name or pf.uploaded_by.username
    meta = receipt_meta or {}
    return PurchaseFileOut(
        id=pf.id,
        purchase_id=pf.purchase_id,
        filename=pf.filename,
        mime_type=pf.mime_type,
        size=pf.size,
        file_type=pf.file_type or "other",
        doc_format=pf.doc_format or "scan",
        content_hash=pf.content_hash,
        is_active=pf.is_active if pf.is_active is not None else True,
        created_at=pf.created_at,
        uploaded_by_id=pf.uploaded_by_id,
        uploaded_by_name=uploaded_by_name,
        receipt_seller_name=meta.get("receipt_seller_name"),
        receipt_total_sum=meta.get("receipt_total_sum"),
        receipt_date=meta.get("receipt_date"),
    )


@router.post("/{pid}/files", response_model=PurchaseFileOut)
async def upload_file(
    pid: int,
    file: UploadFile = File(...),
    file_type: Optional[str] = Form(default="other"),
    doc_format: Optional[str] = Form(default="scan"),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = await db.execute(select(Purchase).where(Purchase.id == pid))
    if not result.scalar_one_or_none():
        raise HTTPException(404, "Закупка не найдена")

    await _check_upload_permission(pid, current_user, db)
    pf = await process_single_file_upload(
        pid, file, file_type, doc_format, db, current_user, upload_dir=UPLOAD_DIR
    )
    return _file_out(pf)


@router.post("/files/bulk-upload")
async def bulk_upload_scan_archive(
    subsidy_id: int = Query(..., description="ID субсидии"),
    dry_run: bool = Query(False, description="Только маппинг, без записи"),
    archive: Optional[UploadFile] = File(None, description=".zip архив"),
    files: Optional[List[UploadFile]] = File(None, description="Файлы из webkitdirectory"),
    paths: Optional[List[str]] = Form(None, description="Relative paths aligned to files"),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Bulk-attach scanned documents to purchases in a subsidy."""
    return await run_bulk_upload_scan_archive(
        subsidy_id=subsidy_id,
        dry_run=dry_run,
        archive=archive,
        files=files,
        paths=paths,
        db=db,
        current_user=current_user,
        upload_dir=UPLOAD_DIR,
    )


@router.patch("/{pid}/files/{fid}", response_model=PurchaseFileOut)
async def update_file_meta(
    pid: int,
    fid: int,
    file_type: Optional[str] = Form(default=None),
    doc_format: Optional[str] = Form(default=None),
    is_active: Optional[str] = Form(default=None),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")
    if file_type is not None:
        if file_type not in FILE_TYPES:
            raise HTTPException(400, f"Неизвестный тип: {file_type}")
        pf.file_type = file_type
    if doc_format is not None:
        if doc_format not in DOC_FORMATS:
            raise HTTPException(400, f"Неизвестный формат: {doc_format}")
        pf.doc_format = doc_format
    if is_active is not None:
        pf.is_active = is_active.lower() in ('true', '1', 'yes')
    await db.commit()
    await db.refresh(pf)
    meta_map = await load_receipt_meta_for_purchase(db, pid, [pf])
    return _file_out(pf, meta_map.get(pf.id))


@router.get("/{pid}/files", response_model=List[PurchaseFileOut])
async def list_files(
    pid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.auth.object_visibility import ensure_purchase_visible
    purchase = await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(select(PurchaseFile).where(PurchaseFile.purchase_id == pid))
    files = result.scalars().all()
    meta_map = await load_receipt_meta_for_purchase(db, pid, files, purchase=purchase)
    return [_file_out(f, meta_map.get(f.id)) for f in files]


async def _try_regen_receipt_png(db, pid: int, fid: int, pf) -> bool:
    """Phase 27.1.11: regenerate PNG receipt file from raw_json if file is missing on disk.
    Returns True if file was successfully regenerated. Idempotent."""
    try:
        from app.routers.purchase_receipts import _render_receipt_png
        from app.models.purchase_receipt import PurchaseReceipt as _PR
        from app.models.purchase import Purchase as _P
        from sqlalchemy import select as _s
        p_row = (await db.execute(_s(_P).where(_P.id == pid))).scalar_one_or_none()
        if p_row and p_row.acceptance_docs:
            for ad in p_row.acceptance_docs:
                if ad.get("file_id") == fid and ad.get("receipt_id"):
                    rcpt = await db.get(_PR, ad["receipt_id"])
                    if rcpt:
                        png_bytes = _render_receipt_png(rcpt)
                        os.makedirs(os.path.dirname(pf.filepath), exist_ok=True)
                        with open(pf.filepath, 'wb') as _f:
                            _f.write(png_bytes)
                        return True
    except Exception as _e:
        import logging
        logging.getLogger(__name__).warning(f"regen receipt PNG failed pid={pid} fid={fid}: {_e}")
    return False


@router.get("/{pid}/files/{fid}/download")
async def download_file(
    pid: int,
    fid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")
    if not os.path.exists(pf.filepath):
        if pf.file_type == 'acceptance_doc' and pf.mime_type == 'image/png':
            await _try_regen_receipt_png(db, pid, fid, pf)
        if not os.path.exists(pf.filepath):
            raise HTTPException(404, "Файл не найден на диске")
    return safe_file_response(pf.filepath, pf.filename, pf.mime_type, "attachment")


@router.get("/{pid}/files/{fid}/view")
async def view_file(
    pid: int,
    fid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")
    if not os.path.exists(pf.filepath):
        if pf.file_type == 'acceptance_doc' and pf.mime_type == 'image/png':
            await _try_regen_receipt_png(db, pid, fid, pf)
        if not os.path.exists(pf.filepath):
            raise HTTPException(404, "Файл не найден на диске")
    return safe_file_response(pf.filepath, pf.filename, pf.mime_type, "inline")


@router.delete("/{pid}/files/{fid}")
async def delete_file(
    pid: int,
    fid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    await _check_upload_permission(pid, current_user, db)

    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")

    purchase = await db.get(Purchase, pid)
    receipts = (await db.execute(
        select(PurchaseReceipt).where(PurchaseReceipt.purchase_id == pid)
    )).scalars().all()

    linked_receipt = None
    all_files: List[PurchaseFile] = [pf]
    if receipts:
        all_files = list((await db.execute(
            select(PurchaseFile).where(PurchaseFile.purchase_id == pid)
        )).scalars().all())
        if not any(getattr(x, "id", None) == pf.id for x in all_files):
            all_files.append(pf)
        linked_receipt = find_receipt_for_purchase_file(
            purchase, receipts, pf, all_purchase_files=all_files
        )

    deleted_receipt_id: Optional[int] = None
    files_to_delete: List[PurchaseFile] = [pf]
    filepaths_to_check: set[str] = {pf.filepath} if getattr(pf, "filepath", None) else set()

    if linked_receipt is not None:
        deleted_receipt_id = linked_receipt.id
        remove_receipt_from_acceptance_docs(purchase, linked_receipt.id, extra_file_id=pf.id)
        linked_file_ids, expected_names = linked_file_ids_and_names_for_receipt(purchase, linked_receipt)
        seen_ids = {pf.id}
        for candidate in all_files:
            cid = getattr(candidate, "id", None)
            if cid is None or cid in seen_ids:
                continue
            is_linked_id = cid in linked_file_ids
            is_expected_png = (
                getattr(candidate, "file_type", None) == "acceptance_doc"
                and getattr(candidate, "filename", None) in expected_names
            )
            if is_linked_id or is_expected_png:
                seen_ids.add(cid)
                files_to_delete.append(candidate)
                if getattr(candidate, "filepath", None):
                    filepaths_to_check.add(candidate.filepath)
        for attr in ("image_path", "filepath"):
            rp = getattr(linked_receipt, attr, None)
            if rp:
                filepaths_to_check.add(rp)

    for del_pf in files_to_delete:
        await db.delete(del_pf)

    if linked_receipt is not None:
        await db.delete(linked_receipt)
        await db.flush()
        await _recompute_from_receipts_core(pid, db)

    await db.commit()

    for fp in filepaths_to_check:
        if fp and os.path.exists(fp):
            ref_count = (await db.execute(
                select(func.count(PurchaseFile.id)).where(PurchaseFile.filepath == fp)
            )).scalar() or 0
            if ref_count == 0:
                os.remove(fp)

    return {"ok": True, "deleted_receipt_id": deleted_receipt_id}
