"""purchase_file_receipts.py — единый источник сопоставления PurchaseFile ↔ PurchaseReceipt (ПРАВИЛО №6).

Используется для:
  - GET    /api/purchases/{pid}/files          (routers/purchase_files.py)
  - GET    /api/purchases/{pid}                (services/purchase_serializers.py)
  - DELETE /api/purchases/{pid}/files/{fid}    (routers/purchase_files.py)
  - DELETE /api/purchases/{pid}/receipts/{rid} (routers/purchase_receipts.py)
"""
from __future__ import annotations

import hashlib
from decimal import Decimal
import logging
import os
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.services import acceptance_docs as _acc_docs

logger = logging.getLogger(__name__)

_CHECK_FILENAME_RE = re.compile(r"^check_(\d+)\.[^.]+$", re.IGNORECASE)


def _norm_path(path: Optional[str]) -> Optional[str]:
    if not path:
        return None
    raw = str(path).strip()
    if not raw:
        return None
    return os.path.normpath(raw).replace("\\", "/")


def _extract_check_stem_id(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    basename = os.path.basename(str(name).replace("\\", "/"))
    m = _CHECK_FILENAME_RE.match(basename)
    return m.group(1) if m else None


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


def _build_file_to_receipt_map(
    purchase: Optional[Purchase],
    receipts: Sequence[PurchaseReceipt],
    files: Sequence[PurchaseFile],
) -> Dict[int, PurchaseReceipt]:
    """Единое сопоставление PurchaseFile.id -> PurchaseReceipt.

    Способы связи (по приоритету):
      1) purchase.acceptance_docs[i].file_id == pf.id -> receipt_id
      2) image_path / filepath на PurchaseReceipt совпадает с pf.filepath
      3) имя файла (pf.filename или basename(pf.filepath)): check_<fd>.*
         (или check_<receipt.id>.* как fallback, если fd не совпал)
      4) совпадение пути на диске (pf.filepath) с другим уже сопоставленным
         PurchaseFile этой же закупки.
    """
    if not files or not receipts:
        return {}

    receipts_by_id = {r.id: r for r in receipts if getattr(r, "id", None) is not None}
    receipts_by_fd: Dict[str, PurchaseReceipt] = {}
    receipts_by_id_str: Dict[str, PurchaseReceipt] = {}
    receipt_by_image_path: Dict[str, PurchaseReceipt] = {}

    for r in receipts:
        fd = getattr(r, "fiscal_document_number", None)
        if fd:
            receipts_by_fd.setdefault(str(fd), r)
        rid = getattr(r, "id", None)
        if rid is not None:
            receipts_by_id_str.setdefault(str(rid), r)
        for attr in ("image_path", "filepath"):
            norm_r_path = _norm_path(getattr(r, attr, None))
            if norm_r_path:
                receipt_by_image_path.setdefault(norm_r_path, r)

    direct_file_id_to_receipt: Dict[int, PurchaseReceipt] = {}
    for r in receipts:
        rfid = getattr(r, "file_id", None)
        if rfid is not None:
            direct_file_id_to_receipt[int(rfid)] = r
    acceptance_docs = getattr(purchase, "acceptance_docs", None) if purchase is not None else None
    if acceptance_docs:
        for doc in acceptance_docs:
            if not isinstance(doc, dict):
                continue
            fid = doc.get("file_id")
            rid = doc.get("receipt_id")
            if fid is not None and rid in receipts_by_id:
                direct_file_id_to_receipt[int(fid)] = receipts_by_id[rid]

    file_map: Dict[int, PurchaseReceipt] = {}
    matched_paths: Dict[str, PurchaseReceipt] = {}

    for pf in files:
        pf_id = getattr(pf, "id", None)
        if pf_id is None:
            continue
        matched = direct_file_id_to_receipt.get(int(pf_id))
        pf_norm_path = _norm_path(getattr(pf, "filepath", None))
        if matched is None and pf_norm_path:
            matched = receipt_by_image_path.get(pf_norm_path)
        if matched is None:
            for candidate_name in (getattr(pf, "filename", None), getattr(pf, "filepath", None)):
                stem_id = _extract_check_stem_id(candidate_name)
                if stem_id:
                    matched = receipts_by_fd.get(stem_id) or receipts_by_id_str.get(stem_id)
                    if matched is not None:
                        break
        if matched is not None:
            file_map[int(pf_id)] = matched
            if pf_norm_path:
                matched_paths.setdefault(pf_norm_path, matched)

    if matched_paths:
        for pf in files:
            pf_id = getattr(pf, "id", None)
            if pf_id is None or int(pf_id) in file_map:
                continue
            pf_norm_path = _norm_path(getattr(pf, "filepath", None))
            if pf_norm_path and pf_norm_path in matched_paths:
                file_map[int(pf_id)] = matched_paths[pf_norm_path]

    return file_map


def build_receipt_file_meta_map(
    purchase: Optional[Purchase],
    receipts: Sequence[PurchaseReceipt],
    files: Sequence[PurchaseFile],
) -> Dict[int, Dict[str, Any]]:
    """Строит карту file_id -> {receipt_seller_name, receipt_total_sum, receipt_date}."""
    file_map = _build_file_to_receipt_map(purchase, receipts, files)
    return {pf_id: _extract_receipt_meta(receipt) for pf_id, receipt in file_map.items()}


def find_receipt_for_purchase_file(
    purchase: Optional[Purchase],
    receipts: Sequence[PurchaseReceipt],
    pf: PurchaseFile,
    all_purchase_files: Optional[Sequence[PurchaseFile]] = None,
) -> Optional[PurchaseReceipt]:
    """Определяет, связан ли PurchaseFile с каким-либо PurchaseReceipt этой закупки."""
    pf_id = getattr(pf, "id", None)
    if pf_id is None or not receipts:
        return None
    files_to_scan: List[PurchaseFile] = list(all_purchase_files) if all_purchase_files is not None else []
    if not any(getattr(x, "id", None) == pf_id for x in files_to_scan):
        files_to_scan.append(pf)
    file_map = _build_file_to_receipt_map(purchase, receipts, files_to_scan)
    return file_map.get(int(pf_id))


def linked_file_ids_and_names_for_receipt(
    purchase: Optional[Purchase],
    receipt: PurchaseReceipt,
) -> Tuple[Set[int], List[str]]:
    """Возвращает (file_ids из acceptance_docs/receipt.file_id, ожидаемые имена check_<fd|id>.png)."""
    receipt_id = getattr(receipt, "id", None)
    linked_file_ids: Set[int] = set()
    rfid = getattr(receipt, "file_id", None)
    if rfid is not None:
        linked_file_ids.add(int(rfid))
    acceptance_docs = getattr(purchase, "acceptance_docs", None) if purchase is not None else None
    if acceptance_docs and receipt_id is not None:
        for d in acceptance_docs:
            if isinstance(d, dict) and d.get("receipt_id") == receipt_id and d.get("file_id") is not None:
                linked_file_ids.add(int(d["file_id"]))
    fd = getattr(receipt, "fiscal_document_number", None)
    expected_names: List[str] = []
    if fd:
        expected_names.append(f"check_{fd}.png")
    if receipt_id is not None:
        id_name = f"check_{receipt_id}.png"
        if id_name not in expected_names:
            expected_names.append(id_name)
    return linked_file_ids, expected_names


def remove_receipt_from_acceptance_docs(
    purchase: Optional[Purchase],
    receipt_id: int,
    *,
    extra_file_id: Optional[int] = None,
    extra_file_ids: Optional[Iterable[int]] = None,
    fiscal_document_number: Any = None,
) -> list:
    """Убирает записи чека (по receipt_id, file_id и номеру ФД) из acceptance_docs.

    Если после удаления acceptance_docs стал пустым — обнуляет legacy-скаляры
    acceptance_doc_name/number/date/amount, чтобы кэш не держал удалённый чек.
    """
    if not purchase or not getattr(purchase, "acceptance_docs", None):
        return []
    matched_fids: Set[int] = set(int(f) for f in (extra_file_ids or ()) if f is not None)
    if extra_file_id is not None:
        matched_fids.add(int(extra_file_id))
    fd_str = str(fiscal_document_number or "").strip()

    def _matches(d: dict) -> bool:
        doc_rid = d.get("receipt_id")
        if doc_rid is not None:
            return doc_rid == receipt_id
        dfid = d.get("file_id")
        if dfid is not None and matched_fids:
            try:
                if int(dfid) in matched_fids:
                    return True
            except (TypeError, ValueError):
                pass
        if fd_str:
            kind = str(d.get("type") or d.get("name") or "").strip().lower()
            if kind == "чек" and str(d.get("number") or "").strip() == fd_str:
                return True
        return False

    removed = _acc_docs.remove_doc(purchase, _matches)
    if removed and not getattr(purchase, "acceptance_docs", None):
        purchase.acceptance_doc_name = None
        purchase.acceptance_doc_number = None
        purchase.acceptance_doc_date = None
        purchase.acceptance_doc_amount = None
    return removed


async def delete_receipt_cascade(
    db: AsyncSession,
    purchase: Optional[Purchase],
    purchase_id: int,
    receipt: PurchaseReceipt,
    *,
    files_to_delete: Sequence[PurchaseFile] = (),
    extra_file_id: Optional[int] = None,
) -> Set[str]:
    """Обёртка обратной совместимости над SSOT `receipt_sync.delete_receipt_cascade`."""
    from app.services.receipt_sync import delete_receipt_cascade as _ssot_delete_receipt_cascade

    return await _ssot_delete_receipt_cascade(
        db,
        purchase,
        receipt,
        files_to_delete=files_to_delete,
        extra_file_id=extra_file_id,
        purchase_id=purchase_id,
        cleanup_disk=False,
        force_recalc=False,
    )


async def cleanup_unreferenced_files(db: AsyncSession, filepaths_to_check: Set[str]) -> None:
    """Удаляет файлы с диска, если на них больше не ссылается ни один PurchaseFile."""
    for fp in filepaths_to_check:
        if fp and os.path.exists(fp):
            ref_count = (await db.execute(
                select(func.count(PurchaseFile.id)).where(PurchaseFile.filepath == fp)
            )).scalar() or 0
            if ref_count == 0:
                try:
                    os.remove(fp)
                except OSError as exc:
                    logger.warning("Failed to remove unreferenced file %s: %s", fp, exc)


async def attach_or_reuse_receipt_png(
    db: AsyncSession,
    purchase: Purchase,
    receipt: PurchaseReceipt,
    render_fn: Callable[[PurchaseReceipt], bytes],
    upload_dir: str,
) -> Tuple[Optional[int], bool]:
    """Создать или переиспользовать `check_*.png` для чека, очистив осиротевшие копии."""
    from app.services.receipt_sync import cleanup_orphaned_check_files

    png_bytes = render_fn(receipt)
    content_hash = hashlib.sha256(png_bytes).hexdigest()
    existing_pf = (await db.execute(
        select(PurchaseFile).where(
            PurchaseFile.purchase_id == purchase.id,
            PurchaseFile.content_hash == content_hash,
        ).limit(1)
    )).scalar_one_or_none()

    created = False
    if existing_pf:
        pf_id = existing_pf.id
        keep_path = getattr(existing_pf, "filepath", None)
        if keep_path and not os.path.exists(keep_path):
            try:
                os.makedirs(os.path.dirname(keep_path), exist_ok=True)
                with open(keep_path, "wb") as fh:
                    fh.write(png_bytes)
            except OSError as exc:
                logger.warning("Failed to restore missing receipt file %s: %s", keep_path, exc)
    else:
        dest_dir = os.path.join(upload_dir, str(purchase.id))
        os.makedirs(dest_dir, exist_ok=True)
        receipt_label = f"check_{receipt.fiscal_document_number or receipt.id}.png"
        dest_path = os.path.join(dest_dir, receipt_label)
        with open(dest_path, "wb") as fh:
            fh.write(png_bytes)
        pf = PurchaseFile(
            purchase_id=purchase.id,
            filename=receipt_label,
            original_name=f"Чек № {receipt.fiscal_document_number or receipt.id}.png",
            filepath=dest_path,
            mime_type="image/png",
            size=len(png_bytes),
            file_type="acceptance_doc",
            doc_format="scan",
            content_hash=content_hash,
            is_active=True,
        )
        db.add(pf)
        await db.flush()
        pf_id = pf.id
        keep_path = dest_path
        created = True

    await cleanup_orphaned_check_files(
        db,
        purchase,
        keep_file_ids={pf_id} if pf_id else None,
        keep_filepaths={keep_path} if keep_path else None,
    )
    return pf_id, created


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
