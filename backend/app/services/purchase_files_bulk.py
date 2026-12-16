"""Bulk-upload service for purchase scan archives.

Split out of app/routers/purchase_files.py (Правило №5, < 500 lines).
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import zipfile
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contractor import Contractor
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.services.purchase_files_upload import UPLOAD_DIR


async def _store_purchase_file(
    db: AsyncSession,
    purchase_id: int,
    filename: str,
    data: bytes,
    file_type: str,
    doc_format: str,
    uploaded_by_id: Optional[int] = None,
    upload_dir: str = UPLOAD_DIR,
) -> PurchaseFile:
    """Write bytes to disk and create a PurchaseFile record.

    Mirrors the dedup + path logic of the single-file upload endpoint.
    Does NOT commit — caller is responsible for commit.
    """
    size = len(data)
    content_hash = hashlib.sha256(data).hexdigest()

    # Disk deduplication: reuse existing file path if hash already on disk
    dup_result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.content_hash == content_hash).limit(1)
    )
    dup = dup_result.scalar_one_or_none()

    if dup and dup.filepath and os.path.exists(dup.filepath):
        dest_path = dup.filepath
    else:
        dest_dir = os.path.join(upload_dir, str(purchase_id))
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, filename)
        with open(dest_path, "wb") as fh:
            fh.write(data)

    mime_type, _ = mimetypes.guess_type(filename)
    if not mime_type or mime_type == "application/octet-stream":
        fn_lower = (filename or "").lower()
        if fn_lower.endswith((".tif", ".tiff", ".jtif")):
            mime_type = "image/tiff"
        elif fn_lower.endswith((".jpg", ".jpeg", ".jfif")):
            mime_type = "image/jpeg"
        elif fn_lower.endswith(".webp"):
            mime_type = "image/webp"
        elif fn_lower.endswith((".heic", ".heif")):
            mime_type = "image/heic"
    mime_type = mime_type or "application/octet-stream"

    pf = PurchaseFile(
        purchase_id=purchase_id,
        filename=filename,
        original_name=filename,
        filepath=dest_path,
        mime_type=mime_type,
        size=size,
        file_type=file_type,
        doc_format=doc_format,
        content_hash=content_hash,
        is_active=True,
        uploaded_by_id=uploaded_by_id,
    )
    db.add(pf)
    return pf


def _infer_file_type(name: str) -> str:
    """Map filename (lowercased) to one of the 9 canonical file_type keys."""
    n = name.lower()
    if "договор" in n:
        return "contract"
    if "акт" in n:
        return "act"
    if "счет" in n or "счёт" in n:
        return "invoice"
    if "упд" in n:
        return "upd"
    if "служебн" in n or " сз" in n or n.startswith("сз") or "_сз" in n:
        return "service_note"
    if "кп" in n:
        return "kp"
    if "приказ" in n:
        return "order"
    if "протокол" in n:
        return "protocol"
    return "other"


def _infer_doc_format(name: str) -> str:
    """Determine doc_format from file extension."""
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext in {"pdf", "jpg", "jpeg", "png", "tif", "tiff", "jtif", "jfif", "webp", "heic", "heif"}:
        return "scan"
    if ext in {"docx", "xlsx", "doc", "xls"}:
        return "editable"
    return "scan"


def _parse_folder_inn(folder_name: str) -> Optional[str]:
    """Extract ИНН (10 or 12 digits) from folder name. Prefer 12 digits."""
    tokens = re.findall(r"\d{10,12}", folder_name)
    twelves = [t for t in tokens if len(t) == 12]
    tens = [t for t in tokens if len(t) == 10]
    if twelves:
        return twelves[0]
    if tens:
        return tens[0]
    return None


def _parse_folder_sum(folder_name: str) -> Optional[Decimal]:
    """Extract contract sum from folder name, if present."""
    pattern = r"(\d[\d\u00a0 ]*(?:[.,]\d+)?)"
    candidates = re.findall(pattern, folder_name)
    for raw in reversed(candidates):  # prefer rightmost / largest
        normalized = re.sub(r"[\u00a0 ]", "", raw).replace(",", ".")
        try:
            val = Decimal(normalized)
            if val > 0:
                return val
        except InvalidOperation:
            pass
    return None


def _is_hidden(path_part: str) -> bool:
    return path_part.startswith(".") or path_part == "__MACOSX"


async def run_bulk_upload_scan_archive(
    subsidy_id: int,
    dry_run: bool,
    archive: Optional[UploadFile],
    files: Optional[List[UploadFile]],
    paths: Optional[List[str]],
    db: AsyncSession,
    current_user,
    *,
    upload_dir: str = UPLOAD_DIR,
) -> Dict[str, Any]:
    """Bulk-attach scanned documents to purchases in a subsidy."""
    folder_files: Dict[str, List[tuple]] = {}

    if archive is not None:
        zip_bytes = await archive.read()
        try:
            zf = zipfile.ZipFile(BytesIO(zip_bytes))
        except zipfile.BadZipFile:
            raise HTTPException(400, "Файл не является корректным ZIP-архивом")

        for member in zf.infolist():
            if member.is_dir():
                continue
            parts = member.filename.replace("\\", "/").split("/")
            if any(_is_hidden(p) for p in parts):
                continue
            if len(parts) < 2:
                continue
            top_folder = parts[0]
            basename = parts[-1]
            if _is_hidden(basename):
                continue
            data = zf.read(member.filename)
            folder_files.setdefault(top_folder, []).append((basename, data))

    elif files:
        if paths and len(paths) != len(files):
            raise HTTPException(400, "Количество paths не совпадает с количеством files")

        for idx, uf in enumerate(files):
            rel_path = (paths[idx] if paths else uf.filename) or uf.filename or ""
            parts = rel_path.replace("\\", "/").split("/")
            if any(_is_hidden(p) for p in parts):
                continue
            top_folder = parts[0] if len(parts) > 1 else "__root__"
            basename = parts[-1]
            data = await uf.read()
            folder_files.setdefault(top_folder, []).append((basename, data))

    else:
        raise HTTPException(400, "Необходимо передать archive (.zip) или files (webkitdirectory)")

    stmt = (
        select(Purchase, Contractor)
        .outerjoin(Contractor, Purchase.contractor_id == Contractor.id)
        .where(Purchase.subsidy_id == subsidy_id)
    )
    rows = (await db.execute(stmt)).all()
    purchases_by_inn: Dict[str, List[tuple]] = {}
    for purchase, contractor in rows:
        inn = contractor.inn if contractor else None
        if inn:
            purchases_by_inn.setdefault(inn, []).append((purchase, contractor))

    attached_count = 0
    skipped_count = 0
    folder_reports = []

    for folder_name, file_list in folder_files.items():
        inn = _parse_folder_inn(folder_name)
        _sum_source = folder_name.replace(inn, " ", 1) if inn else folder_name
        folder_sum = _parse_folder_sum(_sum_source)

        entry: Dict[str, Any] = {
            "folder": folder_name,
            "inn": inn,
            "sum": str(folder_sum) if folder_sum is not None else None,
            "purchase_id": None,
            "contract_number": None,
            "files": [
                {
                    "name": fname,
                    "file_type": _infer_file_type(fname),
                    "doc_format": _infer_doc_format(fname),
                }
                for fname, _ in file_list
            ],
            "status": "skipped",
        }

        if inn is None:
            entry["reason"] = "ИНН не распознан в имени папки"
            skipped_count += 1
            folder_reports.append(entry)
            continue

        candidates = purchases_by_inn.get(inn, [])
        if not candidates:
            entry["reason"] = f"нет закупки с ИНН {inn}"
            skipped_count += 1
            folder_reports.append(entry)
            continue

        matched = candidates
        if folder_sum is not None:
            price_matches = [
                (p, c) for p, c in candidates
                if p.contract_price is not None
                and abs(Decimal(str(p.contract_price)) - folder_sum) < Decimal("1")
            ]
            if price_matches:
                matched = price_matches

        if len(matched) > 1:
            entry["reason"] = f"неоднозначно: {len(matched)} закупок"
            skipped_count += 1
            folder_reports.append(entry)
            continue

        purchase, contractor = matched[0]
        entry["purchase_id"] = purchase.id
        entry["contract_number"] = getattr(purchase, "contract_number", None)
        entry["status"] = "attached"

        if not dry_run:
            for fname, fdata in file_list:
                ft = _infer_file_type(fname)
                df = _infer_doc_format(fname)
                await _store_purchase_file(
                    db=db,
                    purchase_id=purchase.id,
                    filename=fname,
                    data=fdata,
                    file_type=ft,
                    doc_format=df,
                    uploaded_by_id=current_user.id,
                    upload_dir=upload_dir,
                )
            await db.commit()

        attached_count += 1
        folder_reports.append(entry)

    return {
        "dry_run": dry_run,
        "attached": attached_count,
        "skipped": skipped_count,
        "folders": folder_reports,
    }
