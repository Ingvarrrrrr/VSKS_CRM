import os
import shutil
import hashlib
import zipfile
import re
import mimetypes

mimetypes.add_type("image/tiff", ".jtif")
mimetypes.add_type("image/jpeg", ".jfif")
from decimal import Decimal, InvalidOperation
from io import BytesIO
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from fastapi.responses import FileResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.contractor import Contractor
from app.schemas.schemas import PurchaseFileOut
from app.auth.jwt import get_current_user
from app.auth.permissions import _has_key_in_any_org
from app.utils.safe_file_response import safe_file_response
from typing import List, Optional, Dict, Any

router = APIRouter(prefix="/api/purchases", tags=["purchase-files"])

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

    # 4. видимость закупки через общий контур (ПРАВИЛО №6: не плодить свой
    # список ролей/условий — переиспользуем build_visibility_clause).
    # Закрывает прод-баг 01.10: авансовые отчёты (create_purchase не создаёт
    # PurchaseMember) — assigned_user_id/reimbursement_user_id/service_note_by
    # делают закупку видимой автору, но без явного member/approver запись
    # раньше 403-ила на загрузку, хотя пользователь свободно редактирует закупку.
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

    # Владелец (2026-09-17, п.6б): нераспознанный чек (file_type='receipt') не
    # несёт фискальных ФН/ФД/ФП — их дедуп уже делает _create_receipt_with_items
    # по (fn,fd,fp) / (ИНН+дата+сумма), см. receipts_creation.py. Единственный
    # устойчивый признак дубля НЕРАСПОЗНАННОГО файла — хеш его содержимого.
    # Раньше кросс-закупочной проверки не было вовсе: тот же файл принимался в
    # любое количество закупок молча (владелец внёс один чек и в 945, и в 941 —
    # оба приняли). Формулировка отказа — тот же хелпер, что у распознанных
    # чеков (_raise_receipt_duplicate_detail), второй механизм не заводим
    # (ПРАВИЛО №6).
    #
    # ИСПРАВЛЕНО (независимая приёмка, 2026-09-17, п.2 — приватность): раньше
    # поиск шёл по ВСЕЙ таблице purchase_files без учёта того, вправе ли
    # пользователь вообще видеть закупку-владельца найденного файла. Две разные
    # организации, загрузившие байт-идентичный файл (шаблон/пустой бланк),
    # получали 409 с номером ЧУЖОЙ закупки — утечка между организациями И
    # ложная блокировка (у второй организации это не дубль, а совпадение
    # шаблона). Ограничиваем поиск дубля тем же контуром видимости, что и
    # список закупок пользователя — переиспользуем build_visibility_clause()
    # (app/auth/visibility.py), а не пишем свой фильтр (ПРАВИЛО №6). Если
    # совпадение по хешу лежит в закупке ВНЕ контура пользователя — оно просто
    # не находится этим запросом, дубль-проверка на него не срабатывает
    # (загрузка проходит как обычно, без чужих реквизитов и без блокировки).
    # Совпадение ВНУТРИ контура (тот же аккаунт/орг-доступ) — тот же 409 с
    # номером документа, что и раньше.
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
        # visibility_clause is None только для SaaS-ролей (superadmin и т.п.) —
        # для них фильтр не нужен, они и так видят всё (см. docstring
        # build_visibility_clause).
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
        dest_dir = os.path.join(UPLOAD_DIR, str(pid))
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
    # Reload with relationship
    result2 = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == pf.id)
    )
    pf = result2.scalar_one()
    return _file_out(pf)


# ---------------------------------------------------------------------------
# Internal helper: store one file for bulk-upload (reuses same disk/db logic)
# ---------------------------------------------------------------------------

async def _store_purchase_file(
    db: AsyncSession,
    purchase_id: int,
    filename: str,
    data: bytes,
    file_type: str,
    doc_format: str,
    uploaded_by_id: Optional[int] = None,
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
        dest_dir = os.path.join(UPLOAD_DIR, str(purchase_id))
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


# ---------------------------------------------------------------------------
# Helpers for bulk-upload matching
# ---------------------------------------------------------------------------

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
    # Match numbers like 1 234 567,89 or 1234567.89 or 1 234 567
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


# ---------------------------------------------------------------------------
# Bulk-upload endpoint
# ---------------------------------------------------------------------------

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
    """Bulk-attach scanned documents to purchases in a subsidy.

    Two input modes:
    - Single .zip file (archive param) — unzipped in memory.
    - Multiple files + paths (files/paths params) — webkitdirectory upload.

    Folders are matched to purchases by ИНН + contract_price within the subsidy.
    Returns a mapping report. With dry_run=True nothing is written.
    """
    # ------------------------------------------------------------------
    # 1. Collect (folder_key → list[(filename, bytes)]) mapping
    # ------------------------------------------------------------------
    folder_files: Dict[str, List[tuple]] = {}  # folder_name → [(filename, data)]

    if archive is not None:
        # Mode A: zip archive
        zip_bytes = await archive.read()
        try:
            zf = zipfile.ZipFile(BytesIO(zip_bytes))
        except zipfile.BadZipFile:
            raise HTTPException(400, "Файл не является корректным ZIP-архивом")

        for member in zf.infolist():
            if member.is_dir():
                continue
            parts = member.filename.replace("\\", "/").split("/")
            # Skip macOS artifacts and hidden entries
            if any(_is_hidden(p) for p in parts):
                continue
            if len(parts) < 2:
                # File at zip root — skip (no folder grouping)
                continue
            top_folder = parts[0]
            basename = parts[-1]
            if _is_hidden(basename):
                continue
            data = zf.read(member.filename)
            folder_files.setdefault(top_folder, []).append((basename, data))

    elif files:
        # Mode B: webkitdirectory — parallel lists files + paths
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

    # ------------------------------------------------------------------
    # 2. Load all purchases for this subsidy (joined to contractor for ИНН)
    # ------------------------------------------------------------------
    stmt = (
        select(Purchase, Contractor)
        .outerjoin(Contractor, Purchase.contractor_id == Contractor.id)
        .where(Purchase.subsidy_id == subsidy_id)
    )
    rows = (await db.execute(stmt)).all()
    # Build indexed structures
    purchases_by_inn: Dict[str, List[tuple]] = {}  # inn → [(purchase, contractor)]
    for purchase, contractor in rows:
        inn = contractor.inn if contractor else None
        if inn:
            purchases_by_inn.setdefault(inn, []).append((purchase, contractor))

    # ------------------------------------------------------------------
    # 3. Match folders → purchases, collect report
    # ------------------------------------------------------------------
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

        # Try to narrow by contract_price if sum was found
        matched = candidates
        if folder_sum is not None:
            price_matches = [
                (p, c) for p, c in candidates
                if p.contract_price is not None
                and abs(Decimal(str(p.contract_price)) - folder_sum) < Decimal("1")
            ]
            if price_matches:
                matched = price_matches
            # else fall back to ИНН-only match (matched stays as candidates)

        if len(matched) > 1:
            entry["reason"] = f"неоднозначно: {len(matched)} закупок"
            skipped_count += 1
            folder_reports.append(entry)
            continue

        # Exactly 1 match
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
    from app.services.purchase_file_receipts import load_receipt_meta_for_purchase
    meta_map = await load_receipt_meta_for_purchase(db, pid, [pf])
    return _file_out(pf, meta_map.get(pf.id))


@router.get("/{pid}/files", response_model=List[PurchaseFileOut])
async def list_files(
    pid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): см. object_visibility.py.
    from app.auth.object_visibility import ensure_purchase_visible
    purchase = await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(select(PurchaseFile).where(PurchaseFile.purchase_id == pid))
    files = result.scalars().all()
    from app.services.purchase_file_receipts import load_receipt_meta_for_purchase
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
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): см. object_visibility.py.
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")
    if not os.path.exists(pf.filepath):
        # Phase 27.1.11: fallback — regenerate PNG from receipt raw_json if missing
        if pf.file_type == 'acceptance_doc' and pf.mime_type == 'image/png':
            await _try_regen_receipt_png(db, pid, fid, pf)
        if not os.path.exists(pf.filepath):
            raise HTTPException(404, "Файл не найден на диске")
    # Баг 2026-09-29 (РЕЕ-2026-00960, файл 54): FileResponse(..., filename=...)
    # заставляет Starlette САМ собрать Content-Disposition — для кириллицы в
    # имени это падает UnicodeEncodeError при кодировании заголовка в latin-1
    # (см. view_file ниже — та же причина, тот же общий RFC5987-хелпер
    # content_disposition, ПРАВИЛО №6, не второй способ). filename= в
    # FileResponse больше не передаём — заголовок собираем сами.
    # Аудит безопасности 2026-10-20: disposition/media_type теперь выбирает
    # ОДНА функция (app/utils/safe_file_response.py) — mime_type клиента вне
    # безопасного списка (напр. "text/html") уходит как application/octet-stream,
    # даже под attachment, плюс X-Content-Type-Options: nosniff.
    return safe_file_response(pf.filepath, pf.filename, pf.mime_type, "attachment")


@router.get("/{pid}/files/{fid}/view")
async def view_file(
    pid: int,
    fid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): см. object_visibility.py.
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(
        select(PurchaseFile).where(PurchaseFile.id == fid, PurchaseFile.purchase_id == pid)
    )
    pf = result.scalar_one_or_none()
    if not pf:
        raise HTTPException(404, "Файл не найден")
    if not os.path.exists(pf.filepath):
        # Phase 27.1.11: fallback — regenerate PNG from receipt raw_json if missing
        if pf.file_type == 'acceptance_doc' and pf.mime_type == 'image/png':
            await _try_regen_receipt_png(db, pid, fid, pf)
        if not os.path.exists(pf.filepath):
            raise HTTPException(404, "Файл не найден на диске")
    # Баг 2026-09-29 (РЕЕ-2026-00960, purchase.id=960, файл id=54, "Gmail -
    # Чек + (1) подарок. 6 510,00 ₽.pdf"): голый f'inline; filename="{pf.
    # filename}"' с кириллицей/эмодзи в имени валил 500 UnicodeEncodeError —
    # Starlette кодирует значения заголовков в latin-1, кириллица туда не
    # влезает. RFC 5987 (filename= ASCII-fallback + filename*=UTF-8'') — тот
    # же общий хелпер, что уже используют документы/экспорт (ПРАВИЛО №6, см.
    # app/utils/http.py::content_disposition), второй механизм не заводим.
    #
    # Аудит безопасности 2026-10-20 (XSS через вложение): pf.mime_type — это
    # file.content_type КЛИЕНТА при загрузке, не проверялся сервером. "Да
    # будет text/html" в ALLOWED_MIME (для чеков proverkacheka.com) здесь
    # означало, что загруженный .html открывался inline КАК СТРАНИЦА САЙТА —
    # встроенный <script> исполнялся в origin приложения. safe_file_response
    # (app/utils/safe_file_response.py) — inline остаётся только для
    # растровых изображений и PDF, всё остальное понижается до attachment +
    # application/octet-stream (плюс X-Content-Type-Options: nosniff).
    # Просмотр в браузере для text/html/SVG больше не предлагается — файл
    # остаётся прикреплённым (загрузка не запрещена), но скачивается, не
    # рендерится как сайт.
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
    # Only delete file from disk if no other records reference it
    ref_count = (await db.execute(
        select(func.count(PurchaseFile.id)).where(
            PurchaseFile.filepath == pf.filepath, PurchaseFile.id != pf.id
        )
    )).scalar()
    await db.delete(pf)
    await db.commit()
    if ref_count == 0 and os.path.exists(pf.filepath):
        os.remove(pf.filepath)
    return {"ok": True}
