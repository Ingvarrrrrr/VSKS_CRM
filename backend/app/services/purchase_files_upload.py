"""Upload config & single-file upload service for purchase files.

Split out of app/routers/purchase_files.py (Правило №5, < 500 lines).
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
from typing import Optional

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile

mimetypes.add_type("image/tiff", ".jtif")
mimetypes.add_type("image/jpeg", ".jfif")

UPLOAD_DIR = "/app/uploads"
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

ALLOWED_MIME = {
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "image/jpeg",
    "image/jpg",
    "image/png",
    # Phase: приём чеков без автораспознавания (PDF/TIF/HEIC — QR/HTML-парсер
    # их не читает, но владелец должен иметь возможность прикрепить файл, а не
    # получить отказ) + HTML-экспорт proverkacheka.com, который парсится, но
    # тоже может прикрепляться как файл, если парсинг не удался.
    "text/html",
    "image/tiff",
    "image/x-tiff",
    "image/jtif",
    "image/jfif",
    "image/pjpeg",
    "image/webp",
    "image/heic",
}

# Scan — только изображения/PDF; editable — только Office-форматы.
# "receipt" (см. FILE_TYPES) в этот словарь не входит — формат чека
# проверяется только верхним ALLOWED_MIME, см. FORMAT_RULE_EXEMPT_TYPES ниже.
FORMAT_RULES = {
    "scan": {
        "application/pdf",
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/tiff",
        "image/x-tiff",
        "image/jtif",
        "image/jfif",
        "image/pjpeg",
        "image/webp",
        "image/heic",
    },
    "editable": {
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    },
}

FILE_TYPES = {
    "kp":                        "КП",
    "service_note":              "Служебная записка",
    "protocol":                  "Протокол закупки",
    "invoice":                   "Счёт",
    "order":                     "Приказ",
    "upd":                       "УПД",
    "contract":                  "Договор",
    "act":                       "Акт",
    "other":                     "Прочее",
    "fabrikant_instruction":     "Фабрикант: Инструкция",
    "fabrikant_application_form":"Фабрикант: Форма заявки",
    "fabrikant_documentation":   "Фабрикант: Документация",
    "fabrikant_contract_project":"Фабрикант: Проект договора",
    "fabrikant_tech_spec":       "Фабрикант: ТЗ",
    # Файл чека без автораспознавания (PDF/TIF/HEIC/нераспознанный HTML) —
    # прикреплён из блока «Чеки» (PurchaseReceiptsBlock.vue), чтобы владелец
    # видел, что файл не пропал, даже когда QR/HTML-парсер не смог его прочитать.
    "receipt":                   "Чек",
}

FABRIKANT_OVERRIDE_TYPES = {
    "fabrikant_instruction",
    "fabrikant_application_form",
    "fabrikant_documentation",
    "fabrikant_contract_project",
    "fabrikant_tech_spec",
}

# file_type, для которых формат НЕ проверяется через FORMAT_RULES (scan/editable) —
# только верхним ALLOWED_MIME. "receipt" сюда входит: чек может быть PDF, TIF,
# HEIC или HTML одновременно, это не укладывается в дихотомию скан/редактируемый.
FORMAT_RULE_EXEMPT_TYPES = FABRIKANT_OVERRIDE_TYPES | {"receipt"}

# file_type, для которых загрузка НОВОГО файла не деактивирует предыдущие
# файлы того же типа в закупке (обычные типы — «последняя версия» документа,
# но чеков к одной закупке может быть законно несколько: PDF + PNG-без-QR +
# JSON и т.д. — все должны остаться видимыми).
MULTI_FILE_TYPES = {"receipt"}

DOC_FORMATS = {"scan", "editable"}


async def process_single_file_upload(
    pid: int,
    file: UploadFile,
    file_type: Optional[str],
    doc_format: Optional[str],
    db: AsyncSession,
    current_user,
    *,
    upload_dir: str = UPLOAD_DIR,
) -> PurchaseFile:
    """Validate, deduplicate, store on disk, and persist PurchaseFile."""
    filename_lower = (file.filename or "").lower()
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if filename_lower.endswith((".tif", ".tiff", ".jtif")):
        if content_type in ("", "application/octet-stream", "image/jtif", "image/x-tiff"):
            content_type = "image/tiff"
    elif filename_lower.endswith((".jpg", ".jpeg", ".jfif")):
        if content_type in ("", "application/octet-stream", "image/jfif", "image/pjpeg"):
            content_type = "image/jpeg"
    elif filename_lower.endswith(".png") and content_type in ("", "application/octet-stream"):
        content_type = "image/png"
    elif filename_lower.endswith(".pdf") and content_type in ("", "application/octet-stream"):
        content_type = "application/pdf"
    elif filename_lower.endswith(".webp") and content_type in ("", "application/octet-stream"):
        content_type = "image/webp"
    elif filename_lower.endswith((".heic", ".heif")) and content_type in ("", "application/octet-stream"):
        content_type = "image/heic"

    if content_type not in ALLOWED_MIME:
        raise HTTPException(400, f"Недопустимый тип файла: {content_type}")

    if file_type not in FILE_TYPES:
        file_type = "other"
    if doc_format not in DOC_FORMATS:
        doc_format = "scan"

    # Validate format rules (fabrikant override types + "receipt" accept any
    # ALLOWED_MIME format — see FORMAT_RULE_EXEMPT_TYPES)
    if file_type not in FORMAT_RULE_EXEMPT_TYPES:
        allowed_for_format = FORMAT_RULES.get(doc_format)
        if allowed_for_format and content_type not in allowed_for_format:
            if doc_format == "scan":
                raise HTTPException(400, "Скан-копии: допускаются только JPEG, PNG, PDF. Редактируемые файлы (Word, Excel) нельзя загружать как скан.")
            else:
                raise HTTPException(400, "Редактируемые документы: допускаются только Word и Excel. JPEG и PDF нельзя загружать как редактируемый файл.")

    # Read file into memory for hashing and size check
    contents = await file.read()
    size = len(contents)

    if size > MAX_FILE_SIZE:
        raise HTTPException(400, f"Файл превышает максимальный размер 50 МБ (загружено {size // (1024*1024)} МБ)")

    # Content-based deduplication
    content_hash = hashlib.sha256(contents).hexdigest()

    # Check if this exact file already exists in THIS purchase
    same_purchase_dup = await db.execute(
        select(PurchaseFile).where(
            PurchaseFile.purchase_id == pid,
            PurchaseFile.content_hash == content_hash,
        ).limit(1)
    )
    if same_purchase_dup.scalar_one_or_none():
        raise HTTPException(409, "Этот файл уже загружен в данную закупку (идентичное содержимое)")

    # Кросс-закупочный дедуп нераспознанных чеков (file_type='receipt') в пределах контура видимости
    if file_type == 'receipt':
        from app.auth.visibility import build_visibility_clause
        visibility_clause = await build_visibility_clause(current_user, db, 'purchase')
        cross_dup_query = (
            select(PurchaseFile)
            .join(Purchase, Purchase.id == PurchaseFile.purchase_id)
            .where(
                PurchaseFile.content_hash == content_hash,
                PurchaseFile.file_type == 'receipt',
                PurchaseFile.is_active == True,
                PurchaseFile.purchase_id != pid,
            )
        )
        if visibility_clause is not None:
            cross_dup_query = cross_dup_query.where(visibility_clause)
        cross_purchase_dup = (await db.execute(cross_dup_query.limit(1))).scalar_one_or_none()
        if cross_purchase_dup:
            from app.services.receipts_creation import _raise_receipt_duplicate_detail
            await _raise_receipt_duplicate_detail(cross_purchase_dup.purchase_id, pid, None, db)

    # Check if file with same hash exists anywhere (for disk dedup)
    dup_result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.content_hash == content_hash).limit(1)
    )
    dup = dup_result.scalar_one_or_none()

    if dup and dup.filepath and os.path.exists(dup.filepath):
        # Reuse existing file on disk
        dest_path = dup.filepath
    else:
        # Write new file to disk
        dest_dir = os.path.join(upload_dir, str(pid))
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, file.filename)
        with open(dest_path, "wb") as f:
            f.write(contents)

    # Deactivate other files of same type in this purchase — skipped for
    # MULTI_FILE_TYPES (receipt: several files legitimately coexist).
    if file_type not in MULTI_FILE_TYPES:
        await db.execute(
            PurchaseFile.__table__.update()
            .where(
                PurchaseFile.purchase_id == pid,
                PurchaseFile.file_type == file_type,
                PurchaseFile.is_active == True,
            )
            .values(is_active=False)
        )

    pf = PurchaseFile(
        purchase_id=pid,
        filename=file.filename,
        original_name=file.filename,
        filepath=dest_path,
        mime_type=content_type,
        size=size,
        file_type=file_type,
        doc_format=doc_format,
        content_hash=content_hash,
        is_active=True,
        uploaded_by_id=current_user.id,
    )
    db.add(pf)
    await db.commit()
    await db.refresh(pf)
    result2 = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == pf.id)
    )
    return result2.scalar_one()
