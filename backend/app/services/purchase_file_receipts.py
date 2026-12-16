"""purchase_file_receipts.py — обогащение списка файлов закупки метаданными чеков (ПРАВИЛО №6).

Единственный источник сопоставления PurchaseFile ↔ PurchaseReceipt для:
  - GET /api/purchases/{pid}/files (routers/purchase_files.py)
  - GET /api/purchases/{pid}       (services/purchase_serializers.py)
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt


def _extract_receipt_meta(receipt: PurchaseReceipt) -> Dict[str, Any]:
    """Извлекает (подрядчик, сумма, ISO-дата) из PurchaseReceipt."""
    seller_name = getattr(receipt, "seller_name", None) or getattr(receipt, "retail_place", None) or None
    total_sum_raw = getattr(receipt, "total_sum", None)
    total_sum = float(total_sum_raw) if total_sum_raw is not None else None
    dt = getattr(receipt, "receipt_datetime", None)
    receipt_date: Optional[str] = None
    if dt is not None:
        if hasattr(dt, "date"):
            receipt_date = dt.date().isoformat()
        else:
            receipt_date = str(dt)[:10]
    return {
        "receipt_seller_name": seller_name,
        "receipt_total_sum": total_sum,
        "receipt_date": receipt_date,
    }


def build_receipt_file_meta_map(
    purchase: Optional[Purchase],
    receipts: Sequence[PurchaseReceipt],
    files: Sequence[PurchaseFile],
) -> Dict[int, Dict[str, Any]]:
    """Строит карту file_id -> {receipt_seller_name, receipt_total_sum, receipt_date}.

    Приоритет сопоставления:
      1) purchase.acceptance_docs[i].file_id == pf.id -> receipt_id
      2) fallback по имени файла (без пути): check_<fiscal_document_number>.png
         (или check_<receipt.id>.png, если fiscal_document_number отсутствует).
    """
    if not files or not receipts:
        return {}

    receipts_by_id = {r.id: r for r in receipts if getattr(r, "id", None) is not None}
    file_id_to_receipt: Dict[int, PurchaseReceipt] = {}

    acceptance_docs = getattr(purchase, "acceptance_docs", None) if purchase is not None else None
    if acceptance_docs:
        for doc in acceptance_docs:
            if not isinstance(doc, dict):
                continue
            fid = doc.get("file_id")
            rid = doc.get("receipt_id")
            if fid is not None and rid in receipts_by_id:
                file_id_to_receipt[int(fid)] = receipts_by_id[rid]

    filename_to_receipt: Dict[str, PurchaseReceipt] = {}
    for r in receipts:
        fd = getattr(r, "fiscal_document_number", None)
        if fd:
            filename_to_receipt.setdefault(f"check_{fd}.png", r)
        rid = getattr(r, "id", None)
        if rid is not None:
            filename_to_receipt.setdefault(f"check_{rid}.png", r)

    result: Dict[int, Dict[str, Any]] = {}
    for pf in files:
        matched = file_id_to_receipt.get(pf.id)
        if matched is None and getattr(pf, "filename", None):
            basename = os.path.basename(pf.filename.replace("\\", "/"))
            matched = filename_to_receipt.get(basename)
        if matched is not None:
            result[pf.id] = _extract_receipt_meta(matched)
    return result


async def load_receipt_meta_for_purchase(
    db: AsyncSession,
    purchase_id: int,
    files: Sequence[PurchaseFile],
    purchase: Optional[Purchase] = None,
) -> Dict[int, Dict[str, Any]]:
    """Загружает чеки закупки (и purchase при отсутствии) и возвращает карту метаданных."""
    if not files:
        return {}
    if purchase is None:
        purchase = await db.get(Purchase, purchase_id)
    receipts = (await db.execute(
        select(PurchaseReceipt).where(PurchaseReceipt.purchase_id == purchase_id)
    )).scalars().all()
    if not receipts:
        return {}
    return build_receipt_file_meta_map(purchase, receipts, files)
