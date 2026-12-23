"""Purchase receipts router (Phase 21).

Historical module — sliced up (Правило №5, сессия 2026-09-08) into:
  app/services/receipts_parsing.py    — FNS-JSON/QR/HTML parsing, item matching
  app/services/receipts_render.py     — PDF/PNG rendering
  app/services/receipts_creation.py   — insert PurchaseReceipt + PurchaseItem rows
  app/services/receipts_recompute.py  — recompute + exact-duplicate cleanup
  app/routers/purchase_receipts_import.py    — JSON/QR/QR-fetch import endpoints
  app/routers/purchase_receipts_recompute.py — recompute/dedup endpoints
  app/routers/purchase_receipts_export.py    — PDF/PNG export endpoints

This module keeps the basic CRUD endpoints (list/create-manual/delete) and
re-exports every private helper that external modules import directly
(contractors.py, diag.py, purchases.py, backfills.py, purchase_files.py,
purchase_items_import.py, services/documents/stages_receipts.py) so
`from app.routers.purchase_receipts import _whatever` keeps working
unchanged — do not remove these re-exports without updating every caller.

5 endpoints scoped under /api/purchases/{purchase_id}/receipts:
  GET    /                — list receipts of a purchase
  POST   /import-json     — multipart upload of FNS mobile-app JSON export
  POST   /from-qr         — body { qr: "t=...&s=...&fn=..." } from QR scan
  POST   /                — manual entry (fiscal data + optional items)
  DELETE /{receipt_id}    — remove a receipt, its files and its PurchaseItems

Idempotent on (fiscal_drive_number, fiscal_document_number, fiscal_sign):
re-importing the same receipt returns the existing row, items not duplicated.
"""
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user, OWNER_ROLES
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.models.user import User
from app.schemas.schemas import ReceiptCreate, ReceiptOut
from app.services.purchase_file_receipts import (
    cleanup_unreferenced_files,
    linked_file_ids_and_names_for_receipt,
)
from app.services.receipt_sync import delete_receipt_cascade

# ── re-exports for external callers (see module docstring) ──────────────────
from app.services.receipts_parsing import (  # noqa: F401
    _extract_items,
    _items_match_score,
    _parse_fns_json_receipt,
    _parse_qr_string,
)
from app.services.receipts_creation import (  # noqa: F401
    _create_or_enrich_contractor_from_receipt,
    _create_receipt_with_items,
)
from app.services.receipts_recompute import _recompute_from_receipts_core  # noqa: F401
from app.services.receipts_render import _render_receipt_png  # noqa: F401


router = APIRouter(prefix="/api/purchases", tags=["receipts"])


@router.get("/{purchase_id}/receipts", response_model=List[ReceiptOut])
async def list_receipts(
    purchase_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    rows = (await db.execute(
        select(PurchaseReceipt)
        .where(PurchaseReceipt.purchase_id == purchase_id)
        .order_by(PurchaseReceipt.created_at.desc())
    )).scalars().all()
    return rows


@router.post("/{purchase_id}/receipts", response_model=ReceiptOut)
async def create_receipt_manual(
    purchase_id: int,
    data: ReceiptCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Manual entry of fiscal data + optional items."""
    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    payload = data.model_dump(exclude_unset=True)
    src = payload.pop('source', None) or 'manual'
    raw_dump = data.model_dump(mode='json')
    return await _create_receipt_with_items(
        purchase_id, payload, src, raw_dump, db,
    )


@router.delete("/{purchase_id}/receipts/{receipt_id}")
async def delete_receipt(
    purchase_id: int,
    receipt_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    r = await db.get(PurchaseReceipt, receipt_id)
    if not r or r.purchase_id != purchase_id:
        raise HTTPException(404, "Чек не найден")

    # U-4: при удалении чека — убрать запись из acceptance_docs и удалить
    # связанный файл check_*.png (PurchaseFile), чтобы в списке файлов не
    # оставались висящие «призраки».
    purchase = await db.get(Purchase, purchase_id)
    if current_user.role not in OWNER_ROLES:
        from app.auth.permissions import can_manage_purchase
        from app.routers.purchase_files import _check_upload_permission
        if not (purchase and await can_manage_purchase(current_user, purchase, db)):
            await _check_upload_permission(purchase_id, current_user, db)
    linked_file_ids, expected_names = linked_file_ids_and_names_for_receipt(purchase, r)

    file_conds = [
        (PurchaseFile.file_type == "acceptance_doc") & PurchaseFile.filename.in_(expected_names)
    ]
    if linked_file_ids:
        file_conds.append(PurchaseFile.id.in_(linked_file_ids))
    files_to_delete = (await db.execute(
        select(PurchaseFile).where(
            PurchaseFile.purchase_id == purchase_id,
            or_(*file_conds),
        )
    )).scalars().all()

    filepaths_to_check = await delete_receipt_cascade(
        db,
        purchase,
        r,
        files_to_delete=files_to_delete,
        purchase_id=purchase_id,
        cleanup_disk=False,
        force_recalc=False,
    )
    await _recompute_from_receipts_core(purchase_id, db)
    await db.commit()

    await cleanup_unreferenced_files(db, filepaths_to_check)
    return {"status": "ok"}
