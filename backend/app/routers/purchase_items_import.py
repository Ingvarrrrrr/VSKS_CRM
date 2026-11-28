"""Purchase items-import router — extracted from purchases.py (Phase 16-03).

Разрезание (Правило №5, сессия 2026-09-08): этот файл теперь содержит только
ядро — диагностику, legacy-импорт из Excel и предпросмотр для маппинга колонок.
Остальные эндпоинты вынесены рядом на том же префиксе "/api/purchases":
  - purchase_items_import_mapped.py — /items/import-mapped-nopid, /{pid}/items/import-mapped
  - purchase_items_import_smart.py  — /items/import-smart-nopid, /{pid}/items/import-smart,
                                       /items/import-pdf-debug
  - purchase_items_import_feo.py    — /import/feo-format/template, /import/feo-format
Общая парсинг-логика (OCR/таблицы) — в app/services/items_import_parsing.py;
общие DB-хелперы каталога — в app/services/items_import_catalog.py.

Этот модуль (ядро) содержит:
  GET  /api/purchases/items/import-debug          — диагностика OCR/парсинг-библиотек
  GET  /api/purchases/items/import/template       — download blank xlsx template
  POST /api/purchases/{pid}/items/import          — bulk import from Excel (legacy)
  POST /api/purchases/items/import-preview        — parse file, return headers/samples for mapping

_upsert_product_to_catalog переехал в app/services/items_import_catalog.py, но
импортируется здесь и ре-экспортируется без изменений — app/routers/products.py
делает `from app.routers.purchase_items_import import _upsert_product_to_catalog`.
"""
import logging
from urllib.parse import quote as _url_quote
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from io import BytesIO
from decimal import Decimal
from datetime import datetime

from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.product import Product
from app.services.item_amounts import line_total
from app.auth.jwt import get_current_user, get_single_org_id
from app.auth.permissions import require_tab
from app.models.user import User
from app.services.product_matcher import score as _fuzzy_score, SCORE_AUTO as _SCORE_AUTO
from app.services.feo_plan import assert_tz_not_over_plan
from app.services.product_catalog_match import index_products_by_name, normalize_product_name
from app.services.items_import_parsing import (
    _extract_html_tables,
    _read_excel_rows,
    _ocrmypdf_then_extract_tables,
    build_upd_sheet_extra,
)
from app.utils.numbers import to_decimal
from app.services.qty_price_check import check_qty_price_sum
# Re-export: app/routers/products.py делает
# `from app.routers.purchase_items_import import _upsert_product_to_catalog`.
from app.services.items_import_catalog import _upsert_product_to_catalog, _apply_import_to_existing_product

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Font, PatternFill, Alignment
except ImportError:
    Workbook = None
    load_workbook = None

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/purchases", tags=["purchase-items-import"])

@router.get("/items/import-debug")
async def import_debug(current_user: User = Depends(get_current_user)):
    """Diagnostic: report which OCR/parsing libraries are loaded on the server.

    Use to debug 'PDF не распознаётся' issues. Hit GET /api/purchases/items/import-debug
    after autodeploy completes to verify tesseract/ocrmypdf binaries are installed.
    """
    out: dict = {}
    try:
        import pdfplumber  # noqa: F401
        out["pdfplumber"] = "ok"
    except Exception as e:
        out["pdfplumber"] = f"FAIL: {e}"
    try:
        import pytesseract
        out["pytesseract_python"] = "ok"
        try:
            v = pytesseract.get_tesseract_version()
            out["tesseract_binary"] = f"ok (v{v})"
            langs = pytesseract.get_languages()
            out["tesseract_langs"] = ",".join(sorted(langs))
            out["has_rus"] = "rus" in langs
        except Exception as e:
            out["tesseract_binary"] = f"FAIL: {e}"
    except Exception as e:
        out["pytesseract_python"] = f"FAIL: {e}"
    try:
        from pdf2image import convert_from_bytes  # noqa: F401
        out["pdf2image"] = "ok"
    except Exception as e:
        out["pdf2image"] = f"FAIL: {e}"
    try:
        import ocrmypdf  # noqa: F401
        out["ocrmypdf"] = "ok"
    except Exception as e:
        out["ocrmypdf"] = f"FAIL: {e}"
    try:
        from markitdown import MarkItDown  # noqa: F401
        out["markitdown"] = "ok"
    except Exception as e:
        out["markitdown"] = f"FAIL: {e}"
    try:
        from bs4 import BeautifulSoup  # noqa: F401
        out["beautifulsoup4"] = "ok"
    except Exception as e:
        out["beautifulsoup4"] = f"FAIL: {e}"
    try:
        from openpyxl import load_workbook  # noqa: F401
        out["openpyxl"] = "ok"
    except Exception as e:
        out["openpyxl"] = f"FAIL: {e}"
    # Check ghostscript (needed by ocrmypdf)
    import shutil
    out["ghostscript_bin"] = "ok" if shutil.which("gs") else "MISSING"
    out["pdftoppm_bin"] = "ok" if shutil.which("pdftoppm") else "MISSING"
    out["unpaper_bin"] = "ok" if shutil.which("unpaper") else "MISSING"
    try:
        import pdf_inspector
        out["pdf_inspector"] = f"ok (v{getattr(pdf_inspector, '__version__', '?')})"
    except Exception as e:
        out["pdf_inspector"] = f"FAIL: {e}"
    try:
        import cv2
        out["cv2"] = f"ok (v{cv2.__version__})"
    except Exception as e:
        out["cv2"] = f"FAIL: {e}"
    try:
        from app.utils.pdf_classify import inspect_pdf
        # Minimal single-page PDF with a couple of words, generated via reportlab
        # (already a dependency) rather than hand-built — just to exercise the
        # subprocess plumbing, not to assert anything about classification quality.
        from reportlab.pdfgen import canvas as _rl_canvas
        _buf = BytesIO()
        _c = _rl_canvas.Canvas(_buf)
        _c.drawString(72, 700, "VSKS import-debug test PDF")
        _c.save()
        _tiny_pdf = _buf.getvalue()
        _insp = inspect_pdf(_tiny_pdf, timeout=15)
        if _insp.ok:
            out["pdf_inspector_subprocess"] = "ok"
            # Real values from the library, not documentation guesses — for a
            # 1-page reportlab text PDF we'd *expect* pdf_type=="text",
            # ocr_pages==[], page_count==1, but show whatever actually comes back.
            out["pdf_inspector_result"] = {
                "pdf_type": _insp.pdf_type,
                "confidence": _insp.confidence,
                "page_count": _insp.page_count,
                "has_encoding_issues": _insp.has_encoding_issues,
                "ocr_pages": _insp.ocr_pages,
            }
        else:
            out["pdf_inspector_subprocess"] = f"FAIL: {_insp.error}"
    except Exception as e:
        out["pdf_inspector_subprocess"] = f"FAIL: {e}"
    return out

# ---------------------------------------------------------------------------
# Purchase items import from Excel
# ---------------------------------------------------------------------------

@router.get("/items/import/template")
async def items_import_template(_=Depends(require_tab('purchases'))):
    """Download xlsx template for bulk purchase items import."""
    if not Workbook:
        raise HTTPException(500, "openpyxl не установлен")

    wb = Workbook()
    ws = wb.active
    ws.title = "Позиции"

    headers = ["Наименование позиции", "Описание / ТЗ", "Тип (товар/услуга/работа)", "Количество", "Ед. изм.", "Цена за ед."]
    required = {"Наименование позиции"}

    header_fill = PatternFill("solid", fgColor="1E40AF")
    req_fill = PatternFill("solid", fgColor="1D4ED8")
    header_font = Font(bold=True, color="FFFFFF")

    for ci, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=ci, value=h)
        cell.font = header_font
        cell.fill = req_fill if h in required else header_fill
        cell.alignment = Alignment(horizontal="center")

    example = ["Ноутбук Lenovo ThinkPad", "Технические характеристики...", "товар", "5", "шт", "85000"]
    for ci, val in enumerate(example, 1):
        ws.cell(row=2, column=ci, value=val)

    col_widths = [45, 50, 25, 15, 15, 20]
    for ci, w in enumerate(col_widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=ci).column_letter].width = w

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_url_quote('Шаблон_импорта_позиций_закупки.xlsx', safe='-_.~')}"},
    )


@router.post("/{pid}/items/import")
async def import_items_excel(
    pid: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Bulk import items into a purchase from Excel."""
    fname = (file.filename or '').lower()
    if not fname.endswith(('.xlsx', '.xls')):
        raise HTTPException(400, "Поддерживаются только файлы .xlsx / .xls")

    purchase = await db.get(Purchase, pid)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    content = await file.read()
    try:
        sheets = _read_excel_rows(content, fname)
    except Exception as e:
        raise HTTPException(400, f"Не удалось прочитать файл: {e}")
    if not sheets or not sheets[0]:
        raise HTTPException(400, "Файл пустой")
    all_rows = sheets[0]  # первый лист
    header_row = all_rows[0] if all_rows else None
    data_iter = all_rows[1:] if len(all_rows) > 1 else []
    if not header_row:
        raise HTTPException(400, "Файл пустой")

    def _norm(v) -> str:
        return str(v).strip().lower() if v else ''

    # Fuzzy column mapping
    col: dict[str, int] = {}
    for i, h in enumerate(header_row):
        h_str = _norm(h)
        if any(x in h_str for x in ('наименован', 'назван', 'name', 'товар', 'предмет')):
            col.setdefault('item_name', i)
        elif any(x in h_str for x in ('описан', 'description', 'тз', 'техническ', 'specification', 'характерист')):
            col.setdefault('description', i)
        elif any(x in h_str for x in ('тип', 'type', 'вид')):
            col.setdefault('item_type', i)
        elif any(x in h_str for x in ('кол', 'количеств', 'qty', 'quantity')):
            col.setdefault('quantity', i)
        # Шаг 5 (владелец, 2026-08-07): проверка цены ПЕРЕД проверкой ед.изм. — заголовок
        # шаблона «Цена за единицу» (см. items_import_template выше) содержит подстроку
        # «единицу», которая раньше матчилась веткой ед.изм. ('единиц' in h_str) первой
        # (elif сверху вниз) — колонка цены никогда не находилась, unit_price/total_price
        # молча оставались NULL. Обнаружено при проверке шага 5 «ТЗ не выше плана»: гейт
        # не мог сработать, т.к. цена не читалась из файла вообще.
        elif any(x in h_str for x in ('цена', 'price', 'стоимость', 'за единиц')):
            col.setdefault('unit_price', i)
        elif any(x in h_str for x in ('ед.', 'единиц', 'unit', 'изм')):
            col.setdefault('unit', i)

    if 'item_name' not in col:
        raise HTTPException(400, "Не найдена колонка с наименованием.")

    def _cell(row, field):
        idx = col.get(field)
        if idx is None or idx >= len(row):
            return None
        v = row[idx]
        if v is None:
            return None
        s = str(v).strip()
        if not s or s.lower() in ('none', 'null', '-', '—'):
            return None
        return s

    _to_dec = to_decimal

    # Load products for auto-matching by name
    product_by_name = {}

    TYPE_MAP = {
        'товар': 'товар', 'товары': 'товар', 'product': 'товар', 'goods': 'товар',
        'услуга': 'услуга', 'услуги': 'услуга', 'service': 'услуга',
        'работа': 'работа', 'работы': 'работа', 'work': 'работа',
    }

    added = 0
    matched_catalog = 0
    new_in_catalog = 0
    errors_list = []

    for row_idx, row in enumerate(data_iter, start=2):  # +1 заголовок, +1 — 1-based для пользователя
        item_name = _cell(row, 'item_name')
        if not item_name:
            continue

        description = _cell(row, 'description')
        item_type_raw = (_cell(row, 'item_type') or 'товар').lower().strip()
        item_type = TYPE_MAP.get(item_type_raw, 'товар')
        quantity = _to_dec(_cell(row, 'quantity')) or Decimal('1')
        unit_raw = _cell(row, 'unit')  # без дефолта — для бэкфилла Product.unit
        unit = unit_raw or 'шт'
        unit_price = _to_dec(_cell(row, 'unit_price'))
        total_price = line_total(quantity, unit_price) if unit_price else None

        # Шаг 5 «цена ТЗ не выше плановой» (владелец, 2026-08-07): позиция импорта
        # наследует ФЭО-категорию закупки (feo_planned_item_id импорт не проставляет —
        # это делается отдельно, автоподбором/вручную после импорта). Ошибки
        # аггрегируем по строкам — импорт не должен падать на первой же проблемной
        # позиции, проблемные строки просто не добавляются, остальные — добавляются.
        try:
            await assert_tz_not_over_plan(
                db,
                feo_planned_item_id=None,
                feo_category_id=purchase.feo_category_id,
                quantity=quantity,
                unit_price=unit_price,
                total_price=total_price,
                item_name=item_name,
            )
        except HTTPException as _tz_exc:
            errors_list.append(f"Строка {row_idx}: {_tz_exc.detail}")
            continue

        # Auto-match or create in catalog
        _uname = getattr(current_user, 'full_name', None) or getattr(current_user, 'username', '') or ''
        # 1) exact match (fast path) — normalize_product_name (Правило №6):
        # обрезка пробелов по краям + схлопывание внутренних + lower().
        matched_product = product_by_name.get(normalize_product_name(item_name))
        if not matched_product:
            # 2) fuzzy fallback — find best candidate above SCORE_AUTO threshold
            best_score = 0.0
            best_candidate = None
            for _key, _p in product_by_name.items():
                _s = _fuzzy_score(item_name, _p.name if hasattr(_p, 'name') else _key)
                if _s > best_score:
                    best_score = _s
                    best_candidate = _p
            if best_score >= _SCORE_AUTO and best_candidate is not None:
                matched_product = best_candidate
        if matched_product:
            product_id = matched_product.id
            matched_catalog += 1
            if not unit_price and matched_product.price:
                unit_price = matched_product.price
                total_price = line_total(quantity, unit_price)
            if isinstance(matched_product, Product):
                # Владелец (2026-09-14): точное совпадение ДОПОЛНЯЕТ товар —
                # пустые поля из файла, цена новой записью в историю (не молча
                # перезаписывается), не третья копия правила (Правило №6).
                await _apply_import_to_existing_product(
                    db, matched_product,
                    unit_price=unit_price, description=description or None,
                    import_note=f"Импорт из файла «{file.filename}» (шаблон), {_uname}, {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                    updated_by=_uname,
                    unit=unit_raw,
                    user=current_user,
                )
        else:
            product_id = await _upsert_product_to_catalog(
                db, item_name, item_type, unit_price, description or "",
                import_note=f"Импорт из файла «{file.filename}» (шаблон), {_uname}, {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                updated_by=_uname,
                unit=unit_raw,
                user=current_user,
            )
            product_by_name[normalize_product_name(item_name)] = type('_P', (), {'id': product_id, 'name': item_name, 'price': unit_price})()
            new_in_catalog += 1

        item = PurchaseItem(
            purchase_id=pid,
            product_id=product_id,
            item_name=item_name,
            item_type=item_type,
            quantity=quantity,
            unit=unit,
            unit_price=unit_price,
            total_price=total_price,
            # Своё ТЗ позиции (владелец, 14.10.2026, план item-tz-description.md) —
            # текст из файла в саму позицию, не в каталог (см. комментарий у
            # _apply_import_to_existing_product в items_import_catalog.py).
            tz_description=description,
        )
        db.add(item)
        added += 1

    await db.commit()
    return {"added": added, "matched_catalog": matched_catalog, "new_in_catalog": new_in_catalog, "errors": errors_list}

from app.services.purchase_items_url_loader import (
    load_purchase_items_content,
    extract_preview_sheets,
)

# ---------------------------------------------------------------------------
# Excel import with column mapping (preview + mapped import)
# ---------------------------------------------------------------------------

@router.post("/items/import-preview")
async def import_items_preview(
    request: Request,
    file: Optional[UploadFile] = File(None),
    source_url: Optional[str] = Form(None),
    header_row: Optional[int] = Form(None),
    current_user: User = Depends(get_current_user),
):
    """Read Excel/PDF/DOCX file or cloud source_url and return sheets, headers, and sample rows for column mapping."""
    if not source_url and "source_url" in request.query_params:
        source_url = request.query_params.get("source_url")
    if header_row is None and "header_row" in request.query_params:
        try:
            header_row = int(request.query_params.get("header_row"))
        except (ValueError, TypeError):
            pass

    content, fname, _ = await load_purchase_items_content(file, source_url)
    sheets = extract_preview_sheets(content, fname, header_row=header_row)
    return {"sheets": sheets}
