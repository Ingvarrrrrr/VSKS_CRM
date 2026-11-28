"""Purchase items smart import + PDF-debug — extracted from purchase_items_import.py
(Правило №5, разрезание сессии 2026-09-08).

Handles:
  POST /api/purchases/items/import-smart-nopid  — smart XLSX preview, no purchase yet (wish/new)
  POST /api/purchases/{pid}/items/import-smart  — smart AI-assisted import (markitdown + fallback)
  POST /api/purchases/items/import-pdf-debug    — parser diagnostics for a PDF/file, no import

Same prefix as purchase_items_import.router ("/api/purchases"); all three
paths are at least 2 literal segments longer than purchases.router's
catch-all "/{pid}" (or have none), so registration order relative to it
doesn't matter (see app/routes.py comment next to purchase_items_import
imports). Registered next to purchase_items_import.router for readability.
"""
import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from decimal import Decimal

from app.database import get_db
from app.models.purchase import Purchase
from app.auth.jwt import get_current_user, get_single_org_id
from app.routers.purchases import _has_purchase_write_access
from app.models.user import User
from app.services.item_amounts import line_total
from app.services.purchase_items_url_loader import load_purchase_items_content, slice_smart_workbook
from app.services.items_import_parsing import (
    _try_decode_qr,
    _smart_import_image_ocr,
    _smart_import_xlsx_direct,
    _legacy_extract_tables,
    _legacy_detect_best_table,
)
from app.services.items_import_catalog import _save_smart_preview_to_purchase
from app.services.items_import_limits import apply_import_preview_limit
from app.utils.numbers import to_decimal
from app.services.qty_price_check import check_qty_price_sum
from app.services.request_params import merge_form_over_query
from app.services.product_catalog_match import index_products_by_name
from app.services.items_import_tz_choice import match_catalog_product
from app.models.product import Product
from sqlalchemy import select
import json as _json


async def _annotate_catalog_description(db: AsyncSession, current_user: User, preview: list[dict]) -> None:
    """Preview-ветки (pid): дополняет каждую строку preview `catalog_description`
    — описанием НАЙДЕННОГО товара каталога, тем же матчером (exact+fuzzy), что
    и confirm=true/_save_smart_preview_to_purchase (Правило №6, см.
    app/services/items_import_tz_choice.py::match_catalog_product). "description"
    строки (текст из файла) не трогается — только добавляет поле для окна
    сравнения на фронте (план item-tz-description.md, 14.10.2026)."""
    org_id = get_single_org_id(current_user)
    prod_q = select(Product)
    if org_id:
        prod_q = prod_q.where((Product.org_id == org_id) | (Product.org_id.is_(None)))
    products = (await db.execute(prod_q)).scalars().all()
    product_by_name = index_products_by_name(products)
    for row in preview:
        matched = match_catalog_product(row.get("item_name") or "", product_by_name)
        row["catalog_description"] = (matched.description or None) if matched else None

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/purchases", tags=["purchase-items-import"])

@router.post("/items/import-smart-nopid")
async def import_items_smart_nopid(
    request: Request,
    file: Optional[UploadFile] = File(None),
    source_url: Optional[str] = Form(None),
    sheet_name: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """27.4-26b: XLSX preview БЕЗ purchaseId — для wish / новой закупки.
    Возвращает все позиции через direct openpyxl парсер (не sample-only)."""
    if not source_url and "source_url" in request.query_params:
        source_url = request.query_params.get("source_url")
    if not sheet_name and "sheet_name" in request.query_params:
        sheet_name = request.query_params.get("sheet_name")
    if header_row is None and "header_row" in request.query_params:
        try:
            header_row = int(request.query_params.get("header_row"))
        except (ValueError, TypeError):
            pass

    content, fname, preferred_sheet = await load_purchase_items_content(file, source_url)
    sheet_name = sheet_name or preferred_sheet
    fname_lower = (fname or "").lower()
    if not fname_lower.endswith((".xlsx", ".xls")):
        raise HTTPException(400, "Этот endpoint только для XLSX/XLS. Используйте /import-preview для других форматов.")

    content, sheets_meta = slice_smart_workbook(content, fname, sheet_name=sheet_name, header_row=header_row)

    try:
        preview, columns, warnings = _smart_import_xlsx_direct(content, fname=fname)
    except Exception as e:
        logger.warning("import-smart-nopid failed: %s", e)
        ext = '.xls' if fname_lower.endswith('.xls') else '.xlsx'
        raise HTTPException(400, f"Не удалось распознать файл ({ext}): {e}. Если файл .xls — попробуйте сохранить его как .xlsx (Excel: Файл → Сохранить как → Книга Excel) и повторите.")

    # Владелец (2026-09-16): «для позиций, которые есть в БД, должны
    # подтягиваться картинки» — ТОЧНОЕ совпадение по нормализованному имени
    from app.services.product_catalog_match import (
        effective_photo_url, find_products_by_normalized_names, normalize_product_name,
    )
    _names = [r.get("item_name") for r in preview if r.get("item_name")]
    if _names:
        _matched_by_name = await find_products_by_normalized_names(db, _names)
        for row in preview:
            _prod = _matched_by_name.get(normalize_product_name(row.get("item_name")))
            row["product_id"] = _prod.id if _prod else None
            row["photo_url"] = effective_photo_url(_prod) if _prod else None
            row["catalog_description"] = (_prod.description or None) if _prod else None
            row.setdefault("description", None)
            if _prod and _prod.unit:
                row["unit"] = _prod.unit
    else:
        for row in preview:
            row["product_id"] = None
            row["photo_url"] = None
            row["catalog_description"] = None
            row.setdefault("description", None)

    _limited_preview, _total_in_file, _truncated = apply_import_preview_limit(preview)
    res = {
        "preview": _limited_preview,
        "total_rows": len(preview),
        "total_in_file": _total_in_file,
        "truncated": _truncated,
        "file_type": "excel",
        "columns_found": columns,
        "warnings": warnings,
    }
    if sheets_meta:
        res["sheets"] = sheets_meta
    return res

@router.post("/{pid}/items/import-smart")
async def import_items_smart(
    request: Request,
    pid: int,
    file: Optional[UploadFile] = File(None),
    source_url: Optional[str] = Form(None),
    sheet_name: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    confirm: bool = Query(default=False),
    skip_catalog: bool = Query(default=False, description="Не добавлять несматченные позиции в каталог"),
    resolutions: Optional[str] = Query(default=None, description='JSON {"<row_num>": "recalc_sum"|"recalc_price"|"keep"} — выбор пользователя по строкам с sum_mismatch'),
    tz_choices: Optional[str] = Query(default=None, description='JSON {"<row_num>": "catalog"|"file"} — выбор ТЗ по строке в окне сравнения, по умолчанию "file"'),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Smart import: extract items table from PDF / DOCX / XLSX."""
    _p = await merge_form_over_query(
        request,
        dict(
            confirm=confirm, skip_catalog=skip_catalog, resolutions=resolutions, tz_choices=tz_choices,
            source_url=source_url, sheet_name=sheet_name, header_row=header_row,
        ),
        bool_fields=frozenset({"confirm", "skip_catalog"}),
        int_fields=frozenset({"header_row"}),
    )
    confirm = _p["confirm"]
    skip_catalog = _p["skip_catalog"]
    resolutions = _p["resolutions"]
    tz_choices = _p["tz_choices"]
    source_url = _p.get("source_url") or source_url
    sheet_name = _p.get("sheet_name") or sheet_name
    header_row = _p.get("header_row") or header_row
    try:
        tz_choices_map = _json.loads(tz_choices) if tz_choices else {}
    except Exception:
        tz_choices_map = {}

    purchase = await db.get(Purchase, pid)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")
    if not await _has_purchase_write_access(current_user, db):
        raise HTTPException(403, "Нет прав импортировать позиции в эту закупку.")

    content, fname, preferred_sheet = await load_purchase_items_content(file, source_url)
    sheet_name = sheet_name or preferred_sheet
    filename = (fname or "").lower()

    IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".jtif", ".jfif", ".tif", ".tiff")
    allowed_ext = (".pdf", ".docx", ".doc", ".xlsx", ".xls", ".html", ".htm") + IMAGE_EXTS
    if not any(filename.endswith(ext) for ext in allowed_ext):
        raise HTTPException(400, "Поддерживаются файлы: PDF, DOCX, XLSX/XLS, HTML, JPG/PNG (фото чека)")

    # ── Image pipeline ──────────────────────────────────────────────────────────
    if any(filename.endswith(ext) for ext in IMAGE_EXTS):
        if filename.endswith((".heic", ".heif")):
            try:
                import pillow_heif  # noqa: F401
                pillow_heif.register_heif_opener()
            except ImportError:
                raise HTTPException(
                    400,
                    "Формат HEIC временно не поддерживается. "
                    "Пожалуйста, конвертируйте изображение в JPG перед загрузкой."
                )

        qr_str = _try_decode_qr(content)
        if qr_str:
            from app.routers.purchase_receipts import (
                _create_receipt_with_items as _r_create_receipt,
                _parse_fns_json_receipt,
                _parse_qr_string,
            )
            from app.services.proverkacheka_client import fetch_proverkacheka_check
            _payload = await fetch_proverkacheka_check(qr_str)
            _body = _payload.get("data") or {}
            _receipt_obj = _body.get("json") if isinstance(_body, dict) else None
            if not isinstance(_receipt_obj, dict):
                raise HTTPException(502, "Ответ proverkacheka.com без данных чека")
            _data = _parse_fns_json_receipt(_receipt_obj)
            if not _data.get("fiscal_drive_number"):
                _qr_data = _parse_qr_string(qr_str)
                for _k, _v in _qr_data.items():
                    if _v and not _data.get(_k):
                        _data[_k] = _v
            receipt = await _r_create_receipt(
                pid, _data, "qr_scan", {"qr": qr_str, "proverkacheka": _payload}, db
            )
            return {
                "ok": True,
                "source": "qr_fns",
                "receipt_id": receipt.id,
                "message": "Чек успешно импортирован по QR-коду ФНС. Позиции добавлены в закупку.",
            }

        return _smart_import_image_ocr(content, filename)

    if filename.endswith(".pdf"):
        file_type = "pdf"
    elif filename.endswith((".xlsx", ".xls")):
        file_type = "excel"
    elif filename.endswith((".html", ".htm")):
        file_type = "html"
    else:
        file_type = "docx"

    sheets_meta: list[dict] = []
    if file_type == "excel":
        content, sheets_meta = slice_smart_workbook(content, fname, sheet_name=sheet_name, header_row=header_row)
        try:
            xlsx_preview, xlsx_columns, xlsx_warnings = _smart_import_xlsx_direct(content, fname=filename)
        except Exception as _e:
            logger.warning("Direct XLSX parser failed: %s — fallback to markitdown", _e)
            xlsx_preview, xlsx_columns, xlsx_warnings = [], [], []
        if xlsx_preview:
            if not confirm:
                _limited_xlsx, _total_in_file_xlsx, _truncated_xlsx = apply_import_preview_limit(xlsx_preview)
                await _annotate_catalog_description(db, current_user, _limited_xlsx)
                res_dict = {
                    "preview": _limited_xlsx,
                    "total_rows": len(xlsx_preview),
                    "total_in_file": _total_in_file_xlsx,
                    "truncated": _truncated_xlsx,
                    "file_type": file_type,
                    "columns_found": xlsx_columns,
                    "warnings": xlsx_warnings,
                }
                if sheets_meta:
                    res_dict["sheets"] = sheets_meta
                return res_dict
            try:
                resolutions_map = _json.loads(resolutions) if resolutions else {}
            except Exception:
                resolutions_map = {}
            return await _save_smart_preview_to_purchase(
                pid, xlsx_preview, purchase, db, current_user,
                skip_catalog=skip_catalog, resolutions=resolutions_map,
                tz_choices=tz_choices_map,
            )

    from app.utils.document_to_markdown import (
        file_to_markdown, parse_markdown_tables, pick_best_table, detect_columns,
    )

    try:
        md_text = file_to_markdown(content, filename)
    except Exception as e:
        logger.warning("markitdown conversion failed: %s", e)
        raise HTTPException(400, f"Не удалось обработать файл: {e}")

    # --- Stage 2: Extract tables from Markdown ---
    raw_tables = parse_markdown_tables(md_text)

    # Fallback: if markitdown found no tables, try legacy direct parsing
    if not raw_tables:
        raw_tables = _legacy_extract_tables(content, filename, file_type)

    if not raw_tables:
        raise HTTPException(
            400,
            "Таблицы в документе не найдены. "
            "Убедитесь что документ содержит таблицу с колонкой «Наименование»."
        )

    # --- Stage 3: Detect columns ---
    result = pick_best_table(raw_tables)
    _is_upd = False
    if result is None:
        # Fallback: manual column detection on raw tables
        best_table, best_col, best_header_row, _is_upd = _legacy_detect_best_table(raw_tables)
    else:
        best_table, best_header_row = result
        best_col = detect_columns(best_table[best_header_row])

    if not best_table or "item_name" not in best_col:
        raise HTTPException(400, "Не удалось найти таблицу с позициями. Убедитесь что документ содержит колонку «Наименование».")

    TYPE_MAP = {
        "товар": "товар", "товары": "товар", "product": "товар",
        "услуга": "услуга", "услуги": "услуга", "service": "услуга",
        "работа": "работа", "работы": "работа",
    }

    _to_dec = to_decimal
    md_warnings: list[dict] = []

    def _parse_row(row: list[str], row_num: int):
        def _get(field: str) -> str:
            idx = best_col.get(field)
            if idx is None or idx >= len(row):
                return ""
            v = row[idx].strip()
            return "" if v.lower() in ("none", "null", "-", "—", "") else v

        item_name = _get("item_name")
        if not item_name:
            return None
        item_type = TYPE_MAP.get(_get("item_type").lower(), "товар")
        quantity = _to_dec(_get("quantity"))
        unit_raw = _get("unit") or None  # без дефолта — для бэкфилла Product.unit
        unit = unit_raw or "шт"
        unit_price = _to_dec(_get("unit_price"))
        total_price = _to_dec(_get("total_price"))
        # УПД (задача «НДС сверху», 02.10.2026): колонка 7 — ставка налога;
        # присутствует только когда _is_upd=True (_detect_upd_layout).
        vat_rate_raw = _get("vat_rate") or None
        # Дефект 2 (владелец, 2026-09-14): кол-во × цена ≠ сумма из файла —
        # по ИСХОДНЫМ значениям, до автозаполнения недостающего ниже. УПД:
        # цена (col 4) БЕЗ налога, сумма (col 9) С налогом — сравнение обязано
        # учитывать надбавку (vat_on_top=True), иначе ложное расхождение.
        _mismatch = check_qty_price_sum(
            row_num, item_name, quantity, unit_price, total_price,
            vat_rate=vat_rate_raw, vat_on_top=_is_upd,
        )
        if _mismatch:
            md_warnings.append(_mismatch)
        if unit_price is None and total_price is not None and quantity:
            try:
                unit_price = total_price / quantity
            except Exception:
                pass
        if total_price is None and unit_price is not None and quantity:
            total_price = line_total(quantity or Decimal("1"), unit_price, rate=vat_rate_raw, on_top=_is_upd)
        return {
            "row": row_num,
            "item_name": item_name,
            "item_type": item_type,
            "quantity": float(quantity) if quantity else None,
            "unit": unit,
            "unit_raw": unit_raw,
            "unit_price": float(unit_price) if unit_price else None,
            "total_price": float(total_price) if total_price else None,
            "vat_rate": vat_rate_raw,
        }

    # Лимит 200 (владелец, 14.10.2026): применяется к ИСХОДНЫМ строкам файла
    # (data_rows), не к уже отфильтрованному preview — total_in_file обязан
    # считать все строки файла, включая те, что _parse_row пропустит (junk/
    # пустое имя), иначе число не совпадёт с тем, что человек видит в файле.
    data_rows = best_table[best_header_row + 1:]
    _total_in_file_md = len(data_rows)
    _truncated_md = _total_in_file_md > 200
    preview = [
        r for r in (
            _parse_row(row, best_header_row + 2 + i) for i, row in enumerate(data_rows[:200])
        ) if r
    ]

    if not confirm:
        await _annotate_catalog_description(db, current_user, preview)
        return {
            "preview": preview, "total_rows": len(preview), "file_type": file_type,
            "total_in_file": _total_in_file_md, "truncated": _truncated_md,
            "columns_found": list(best_col.keys()), "warnings": md_warnings,
        }

    try:
        resolutions_map = _json.loads(resolutions) if resolutions else {}
    except Exception:
        resolutions_map = {}
    # Save items to DB (markitdown path — xlsx теперь идёт через _save_smart_preview_to_purchase)
    return await _save_smart_preview_to_purchase(
        pid, preview, purchase, db, current_user,
        skip_catalog=skip_catalog, resolutions=resolutions_map,
        vat_on_top=_is_upd, tz_choices=tz_choices_map,
    )

# ---------------------------------------------------------------------------
# PDF Debug endpoint (import-pdf-debug)
# ---------------------------------------------------------------------------

@router.post("/items/import-pdf-debug")
async def import_pdf_debug(
    file: UploadFile = File(...),
    _: User = Depends(get_current_user),
):
    """Возвращает диагностику парсера для PDF/файла без импорта.

    Полезно для отладки когда Smart Import возвращает 0 строк.
    """
    import io as _io
    content = await file.read()
    result = {
        "filename": file.filename,
        "size_bytes": len(content),
        "pdfplumber_tables": 0,
        "pdfplumber_text_length": 0,
        "ocrmypdf_applied": False,
        "ocrmypdf_available": False,
        "raw_text_preview": "",
        "detected_headers": [],
        "rows_found": 0,
        "errors": [],
    }
    try:
        import pdfplumber
        with pdfplumber.open(_io.BytesIO(content)) as pdf:
            all_tables = []
            all_text = []
            for page in pdf.pages:
                tables = page.extract_tables() or []
                all_tables.extend(tables)
                txt = page.extract_text() or ""
                all_text.append(txt)
            result["pdfplumber_tables"] = len(all_tables)
            full_text = "\n".join(all_text)
            result["pdfplumber_text_length"] = len(full_text)
            result["raw_text_preview"] = full_text[:2000]
            if all_tables and all_tables[0]:
                result["detected_headers"] = [str(c) for c in (all_tables[0][0] or [])]
                result["rows_found"] = sum(max(0, len(t) - 1) for t in all_tables)
    except ImportError:
        result["errors"].append("pdfplumber не установлен")
    except Exception as e:
        result["errors"].append(f"pdfplumber: {type(e).__name__}: {str(e)[:200]}")

    # Если таблиц нет — проверить наличие ocrmypdf
    if result["pdfplumber_tables"] == 0 and result["pdfplumber_text_length"] < 100:
        try:
            import ocrmypdf  # noqa: F401
            result["ocrmypdf_available"] = True
        except ImportError:
            result["ocrmypdf_available"] = False
            result["errors"].append("ocrmypdf не установлен — сканированные PDF не распознаются")

    return result
