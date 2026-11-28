"""purchase_items_url_loader.py — Unified loader and helpers for purchase items import.

Rule #6 (SSOT): One place to validate and fetch spreadsheet bytes whether provided
as a multipart UploadFile or a cloud spreadsheet link (Google Sheets / Yandex Disk).
Provides workbook inspection, row extraction, preview sheets extraction,
sheet slicing for smart import, and row/cell parsing utilities.
"""
from __future__ import annotations

import re
from decimal import Decimal
from io import BytesIO
from typing import Optional
from fastapi import HTTPException, UploadFile

from app.services.cloud_spreadsheet import fetch_spreadsheet_from_url
from app.services.items_import_parsing import (
    _extract_html_tables,
    _read_excel_rows,
    _ocrmypdf_then_extract_tables,
    build_upd_sheet_extra,
)
from app.utils.numbers import to_decimal

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.reader.excel import ExcelReader
except ImportError:
    Workbook = None
    load_workbook = None
    ExcelReader = None

try:
    import xlrd as _xlrd
except ImportError:
    _xlrd = None

try:
    import pdfplumber as _pdfplumber
except ImportError:
    _pdfplumber = None

try:
    from docx import Document as _DocxDocument
except ImportError:
    _DocxDocument = None


async def load_purchase_items_content(
    file: Optional[UploadFile] = None,
    source_url: Optional[str] = None,
    *,
    force_refresh: bool = False,
) -> tuple[bytes, str, Optional[str]]:
    """Loads file content and filename from either UploadFile or cloud source_url."""
    clean_url = (source_url or "").strip()
    if clean_url:
        content, filename, preferred_sheet = await fetch_spreadsheet_from_url(
            clean_url, force_refresh=force_refresh
        )
        return content, filename, preferred_sheet
    if file is not None and getattr(file, "filename", None):
        content = await file.read()
        return content, file.filename or "", None

    raise HTTPException(
        400,
        "Необходимо прикрепить файл или указать ссылку на Google Таблицу / Яндекс Диск (source_url).",
    )


def inspect_workbook_sheets(
    content: bytes,
    fname: str = "",
    header_row: Optional[int] = None,
) -> list[dict]:
    """Returns metadata for all worksheets: [{name, total_rows, header_row_offset}]."""
    hdr_offset = max(header_row - 1, 0) if (header_row is not None and header_row >= 1) else 0
    is_xls = (fname or "").lower().endswith(".xls") or content[:4] == b"\xd0\xcf\x11\xe0"
    if is_xls:
        if _xlrd is None:
            return []
        try:
            wb = _xlrd.open_workbook(file_contents=content, formatting_info=False)
            return [
                {"name": s, "total_rows": max(wb.sheet_by_name(s).nrows - hdr_offset - 1, 0), "header_row_offset": hdr_offset}
                for s in wb.sheet_names()
            ]
        except Exception:
            return []

    if load_workbook is None:
        return []
    _orig = getattr(ExcelReader, "read_chartsheet", None) if ExcelReader else None
    if _orig:
        ExcelReader.read_chartsheet = lambda self, s, r: None
    try:
        wb = load_workbook(BytesIO(content), data_only=True)
        res = [
            {"name": s, "total_rows": max((wb[s].max_row or 0) - hdr_offset - 1, 0), "header_row_offset": hdr_offset}
            for s in wb.sheetnames if hasattr(wb[s], "iter_rows")
        ]
        wb.close()
        return res
    except Exception:
        return []
    finally:
        if _orig and ExcelReader:
            ExcelReader.read_chartsheet = _orig


def extract_file_rows(
    content: bytes,
    fname: str,
    sheet_name: str = "",
    header_row_offset: int = 0,
) -> tuple[list[tuple], int]:
    """Extract rows for column-mapped import from docx/pdf/html/excel."""
    fname_lower = (fname or "").lower()
    skip = header_row_offset + 1

    if fname_lower.endswith((".docx", ".doc")):
        if _DocxDocument is None:
            raise HTTPException(500, "python-docx не установлен")
        doc = _DocxDocument(BytesIO(content))
        all_rows_doc = [tuple(cell.text.strip() for cell in row.cells) for t in doc.tables for row in t.rows]
        if not all_rows_doc:
            all_rows_doc = [(p.text.strip(),) for p in doc.paragraphs if p.text.strip()]
        return (all_rows_doc[skip:] if len(all_rows_doc) > skip else []), skip

    if fname_lower.endswith(".pdf"):
        if _pdfplumber is None:
            raise HTTPException(500, "pdfplumber не установлен")
        pdf = _pdfplumber.open(BytesIO(content))
        all_rows_pdf = [tuple(str(c).strip() if c else "" for c in row) for page in pdf.pages for t in (page.extract_tables() or []) for row in t if t]
        pdf.close()
        return (all_rows_pdf[skip:] if len(all_rows_pdf) > skip else []), skip

    if fname_lower.endswith((".html", ".htm")):
        raw_tables = _extract_html_tables(content, fname)
        if not raw_tables:
            raise HTTPException(400, "В HTML не найдено таблиц")
        chosen: list = []
        if sheet_name and sheet_name.lower().startswith("таблица"):
            try:
                idx = int(sheet_name.split()[-1]) - 1
                if 0 <= idx < len(raw_tables):
                    chosen = raw_tables[idx]
            except (ValueError, IndexError):
                pass
        all_rows_html = [tuple(row) for row in (chosen or max(raw_tables, key=len))]
        return (all_rows_html[skip:] if len(all_rows_html) > skip else []), skip

    is_xls = fname_lower.endswith(".xls") or content[:4] == b"\xd0\xcf\x11\xe0"
    if is_xls:
        sheets = _read_excel_rows(content, fname)
        if not sheets or not sheets[0]:
            raise HTTPException(400, "Файл пустой")
        s_idx = 0
        if sheet_name and sheet_name.lower().startswith("лист"):
            try:
                s_idx = max(int(sheet_name[len("лист"):]) - 1, 0)
            except ValueError:
                pass
        s_idx = s_idx if 0 <= s_idx < len(sheets) else 0
        all_rows = [tuple(r) for r in sheets[s_idx]]
        return (all_rows[skip:] if len(all_rows) > skip else []), skip

    if load_workbook is None:
        raise HTTPException(500, "openpyxl не установлен")
    _orig = getattr(ExcelReader, "read_chartsheet", None) if ExcelReader else None
    if _orig:
        ExcelReader.read_chartsheet = lambda self, s, r: None
    try:
        wb = load_workbook(BytesIO(content), data_only=True)
        valid = [s for s in wb.sheetnames if hasattr(wb[s], "iter_rows")]
        if not valid:
            raise HTTPException(400, "Файл пустой или не содержит рабочих листов")
        target = sheet_name if sheet_name in valid else None
        if not target and sheet_name and sheet_name.lower().startswith("лист"):
            try:
                idx = int(sheet_name[len("лист"):]) - 1
                if 0 <= idx < len(valid):
                    target = valid[idx]
            except ValueError:
                pass
        rows = [tuple(r) for r in wb[target or valid[0]].iter_rows(values_only=True)]
        wb.close()
        return (rows[skip:] if len(rows) > skip else []), skip
    finally:
        if _orig and ExcelReader:
            ExcelReader.read_chartsheet = _orig


def _detect_hdr(rows: list) -> int:
    hints = ("наименован", "назван", "товар", "предмет", "name", "title", "услуг", "работ",
             "цена", "описан", "кол", "тип", "price", "стоимост", "ед.", "единиц", "катег", "сумм", "количеств", "ед. изм")
    best_score, best_idx = 0, 0
    for ri, row in enumerate(rows):
        norm = [str(h).strip().lower() if h is not None else "" for h in row]
        score = sum(1 for h in norm if h and any(x in h for x in hints))
        if score > best_score:
            best_score, best_idx = score, ri
    return best_idx


def _make_sheet_dict(name: str, rows: list, hdr_idx: int) -> dict:
    hdr_rows = rows[hdr_idx:] if len(rows) > hdr_idx else []
    headers = [str(c).strip() if c else f"Столбец {j+1}" for j, c in enumerate(hdr_rows[0])] if hdr_rows else []
    sample = [[str(c).strip() if c is not None else "" for c in r] for r in hdr_rows[1:min(6, len(hdr_rows))]] if hdr_rows else []
    d = {"name": name, "headers": headers, "sample": sample, "total_rows": max(len(rows) - hdr_idx - 1, 0), "header_row_offset": hdr_idx}
    upd = build_upd_sheet_extra(rows)
    if upd:
        d.update(upd)
    return d


def extract_preview_sheets(
    content: bytes,
    fname: str,
    header_row: Optional[int] = None,
) -> list[dict]:
    """Extract sheets with sample rows and auto_mapping for /items/import-preview."""
    fname_lower = (fname or "").lower()
    forced_hdr = max(header_row - 1, 0) if (header_row is not None and header_row >= 1) else None

    if fname_lower.endswith(".pdf"):
        if _pdfplumber is None:
            raise HTTPException(500, "pdfplumber не установлен")
        pdf = _pdfplumber.open(BytesIO(content))
        all_rows = [[str(c).strip() if c else "" for c in row] for page in pdf.pages for t in (page.extract_tables() or []) for row in t if t]
        if not all_rows:
            all_rows = [[p.strip() for p in re.split(r"\t|  +", line) if p.strip()] for page in pdf.pages for line in (page.extract_text() or "").split("\n") if line.strip()]
        pdf.close()
        if not all_rows:
            ocr = _ocrmypdf_then_extract_tables(content)
            all_rows = [row for tbl in (ocr or []) for row in tbl]
        if not all_rows:
            from app.utils.pdf_ocr import ocr_pdf_to_rows_enhanced
            all_rows, ocr_err = ocr_pdf_to_rows_enhanced(content)
            if not all_rows:
                raise HTTPException(400, f"Этот PDF — скан. {ocr_err or 'OCR не смог распознать таблицу.'}")
        return [_make_sheet_dict("PDF", all_rows, forced_hdr if forced_hdr is not None else _detect_hdr(all_rows))]

    if fname_lower.endswith((".docx", ".doc")):
        if _DocxDocument is None:
            raise HTTPException(500, "python-docx не установлен")
        doc = _DocxDocument(BytesIO(content))
        all_rows = [[c.text.strip() for c in r.cells] for t in doc.tables for r in t.rows]
        if not all_rows:
            all_rows = [[p.text.strip()] for p in doc.paragraphs if p.text.strip()]
        if not all_rows:
            raise HTTPException(400, "Не удалось извлечь данные из документа")
        return [_make_sheet_dict("Document", all_rows, forced_hdr if forced_hdr is not None else _detect_hdr(all_rows))]

    if fname_lower.endswith((".html", ".htm")):
        raw_tables = _extract_html_tables(content, fname)
        if not raw_tables:
            raise HTTPException(400, "В HTML-файле не найдено таблиц с данными.")
        sheets_html = [_make_sheet_dict(f"Таблица {i}", tbl, forced_hdr if forced_hdr is not None else _detect_hdr(tbl)) for i, tbl in enumerate(raw_tables, 1) if len(tbl) >= 2]
        if not sheets_html:
            raise HTTPException(400, "В HTML-файле не найдено таблиц с данными.")
        return sheets_html

    is_xls = fname_lower.endswith(".xls") or content[:4] == b"\xd0\xcf\x11\xe0"
    if is_xls:
        raw_sheets = _read_excel_rows(content, fname)
        res = [_make_sheet_dict(f"Лист{i}", s, forced_hdr if forced_hdr is not None else _detect_hdr(s)) for i, s in enumerate(raw_sheets, 1) if s and (forced_hdr is not None or _detect_hdr(s) < len(s))]
        if not res:
            raise HTTPException(400, "Файл не содержит листов с данными")
        return res

    if load_workbook is None:
        raise HTTPException(500, "openpyxl не установлен")
    _orig = getattr(ExcelReader, "read_chartsheet", None) if ExcelReader else None
    if _orig:
        ExcelReader.read_chartsheet = lambda self, s, r: None
    try:
        wb = load_workbook(BytesIO(content), data_only=True)
        res = []
        for sname in wb.sheetnames:
            ws = wb[sname]
            if not hasattr(ws, "iter_rows"):
                continue
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if not rows:
                continue
            res.append(_make_sheet_dict(sname, rows, forced_hdr if forced_hdr is not None else _detect_hdr(rows)))
        wb.close()
        if not res:
            raise HTTPException(400, "Файл не содержит листов с данными")
        return res
    finally:
        if _orig and ExcelReader:
            ExcelReader.read_chartsheet = _orig


def slice_smart_workbook(
    content: bytes,
    fname: str = "",
    sheet_name: Optional[str] = None,
    header_row: Optional[int] = None,
) -> tuple[bytes, list[dict]]:
    """Inspects sheets and slices workbook for smart import if sheet_name or header_row given."""
    fname_lower = (fname or "").lower()
    is_excel = fname_lower.endswith((".xlsx", ".xls")) or content[:4] == b"\xd0\xcf\x11\xe0"
    sheets_meta = inspect_workbook_sheets(content, fname, header_row=header_row) if is_excel else []

    if not is_excel or (not sheet_name and (header_row is None or header_row <= 1)):
        return content, sheets_meta
    if Workbook is None or load_workbook is None:
        return content, sheets_meta

    hdr_offset = (header_row - 2) if (header_row is not None and header_row >= 1) else -1
    data_iter, _ = extract_file_rows(content, fname, sheet_name=sheet_name or "", header_row_offset=hdr_offset)
    if not data_iter:
        return content, sheets_meta

    new_wb = Workbook()
    new_ws = new_wb.active
    new_ws.title = sheet_name or "Sheet1"
    for r in data_iter:
        new_ws.append(list(r))
    buf = BytesIO()
    new_wb.save(buf)
    new_wb.close()
    return buf.getvalue(), sheets_meta


def clean_cell(row: tuple | list, idx: int) -> Optional[str]:
    """Extract and normalize cell value, returning None for empty/null placeholders."""
    if idx < 0 or idx >= len(row) or row[idx] is None:
        return None
    s = str(row[idx]).strip()
    return None if not s or s.lower() in ("none", "null", "-", "—", "0") else s


SKIP_KEYWORDS = frozenset({
    "итого", "всего", "итог", "total", "подитог", "subtotal",
    "поставщик", "покупатель", "заказчик", "исполнитель",
    "генеральный директор", "директор", "бухгалтер", "подпись",
    "м.п.", "м.п", "печать", "ооо", "оао", "зао", "ип ",
    "инн", "кпп", "огрн", "р/с", "к/с", "бик",
    "адрес", "телефон", "email", "банк",
    "примечание", "основание", "договор №", "счёт №", "счет №",
})


def is_junk_row(name_val: str) -> bool:
    """Check if row looks like totals/signatures/footer rather than a product line."""
    low = (name_val or "").lower().strip()
    return any(low.startswith(kw) or low == kw for kw in SKIP_KEYWORDS)


def parse_row_numbers(row: tuple | list, col_quantity: int, col_unit_price: int, col_total_price: int):
    """Parses raw quantity, unit_price, total_price from row."""
    q_raw = to_decimal(clean_cell(row, col_quantity)) if col_quantity >= 0 else None
    q = q_raw if q_raw else Decimal("1")
    up = to_decimal(clean_cell(row, col_unit_price)) if col_unit_price >= 0 else None
    tp = to_decimal(clean_cell(row, col_total_price)) if col_total_price >= 0 else None
    return q_raw, q, up, tp
