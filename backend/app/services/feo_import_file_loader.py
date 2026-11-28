"""Вспомогательная загрузка табличных файлов (Excel/XLS/DOCX/PDF/Cloud URL)
и автоопределение колонок по заголовку для импорта ФЭО — вынесено из
app/routers/feo_import.py (Правило №5: модульность, удержание размера файла < 500 строк).
"""
from io import BytesIO
from typing import Optional, Tuple, List, Any, Dict

from fastapi import HTTPException, UploadFile

try:
    from openpyxl import load_workbook
except ImportError:
    load_workbook = None

try:
    import xlrd as _xlrd_mod
except ImportError:
    _xlrd_mod = None


def find_header_col(
    raw_headers: List[str],
    keywords: List[str],
    used_cols: set[int],
) -> Optional[int]:
    """Ищет первое вхождение любого из keywords в raw_headers среди колонок,
    ещё не занятых в used_cols. При успехе добавляет индекс в used_cols."""
    for kw in keywords:
        for i, h in enumerate(raw_headers):
            if i in used_cols:
                continue
            if kw in h:
                used_cols.add(i)
                return i
    return None


def detect_feo_columns_from_headers(raw_headers: List[str]) -> Dict[str, Optional[int]]:
    """Автоопределение колонок ФЭО по первой строке заголовка.
    Каждая колонка достаётся ровно одному полю (отслеживание used_cols).
    """
    used_cols: set[int] = set()

    def find_col(keywords: list[str]) -> int | None:
        return find_header_col(raw_headers, keywords, used_cols)

    c_subsidy = find_col(["субсидия"])
    c_lvl2 = find_col(["уровень 2", "направление расходов", "level 2"])
    c_lvl3 = find_col(["уровень 3", "тип расходов", "level 3"])
    c_lvl4 = find_col(["уровень 4", "конкретизир", "level 4"])
    c_lvl4b = find_col(["уровень 5 (категория)", "уровень 4б", "конкретизированный (свой)"])
    c_lvl5 = find_col(["наименование позиции", "плановая позиция", "уровень 5", "плановый товар", "level 5"])
    c_qty = find_col(["количество (ур.5)", "количество ур.5", "кол-во (ур.5)", "кол-во ур.5"])

    c_feo_qty_lvl2 = find_col(["кол-во по фэо (ур.2)", "кол-во по фэо ур.2"])
    c_feo_qty_lvl3 = find_col(["кол-во по фэо (ур.3)", "кол-во по фэо ур.3"])
    c_feo_qty_lvl4 = find_col(["кол-во по фэо (ур.4)", "кол-во по фэо ур.4"])
    c_feo_unit_lvl2 = find_col(["ед. изм. по фэо (ур.2)", "ед. изм. по фэо ур.2"])
    c_feo_unit_lvl3 = find_col(["ед. изм. по фэо (ур.3)", "ед. изм. по фэо ур.3"])
    c_feo_unit_lvl4 = find_col(["ед. изм. по фэо (ур.4)", "ед. изм. по фэо ур.4"])
    c_feo_amt_lvl2 = find_col(["стоимость по фэо (ур.2)", "стоимость по фэо ур.2"])
    c_feo_amt_lvl3 = find_col(["стоимость по фэо (ур.3)", "стоимость по фэо ур.3"])
    c_feo_amt_lvl4 = find_col(["стоимость по фэо (ур.4)", "стоимость по фэо ур.4"])

    c_feo_sum_lvl2 = find_col(["сумма по фэо (ур.2)", "сумма по фэо ур.2"])
    c_feo_sum_lvl3 = find_col(["сумма по фэо (ур.3)", "сумма по фэо ур.3"])
    c_feo_sum_lvl4 = find_col(["сумма по фэо (ур.4)", "сумма по фэо ур.4"])

    c_qty_lvl2 = find_col(["плановое кол-во (ур.2)", "плановое кол-во ур.2", "кол-во (ур.2)", "кол-во ур.2", "количество (ур.2)"])
    c_qty_lvl3 = find_col(["плановое кол-во (ур.3)", "плановое кол-во ур.3", "кол-во (ур.3)", "кол-во ур.3", "количество (ур.3)"])
    c_qty_lvl4 = find_col(["плановое кол-во (ур.4)", "плановое кол-во ур.4", "кол-во (ур.4)", "кол-во ур.4", "количество (ур.4)"])
    c_unit_lvl2 = find_col(["ед. изм. плана (ур.2)", "ед. изм. плана ур.2", "ед. изм. (ур.2)", "ед.изм. ур.2", "единица ур.2"])
    c_unit_lvl3 = find_col(["ед. изм. плана (ур.3)", "ед. изм. плана ур.3", "ед. изм. (ур.3)", "ед.изм. ур.3", "единица ур.3"])
    c_unit_lvl4 = find_col(["ед. изм. плана (ур.4)", "ед. изм. плана ур.4", "ед. изм. (ур.4)", "ед.изм. ур.4", "единица ур.4"])

    c_amt_lvl2 = find_col(["плановая стоимость за ед. (ур.2)", "плановая стоимость (ур.2)", "стоимость за ед. (ур.2)", "стоимость ур.2"])
    c_amt_lvl3 = find_col(["плановая стоимость за ед. (ур.3)", "плановая стоимость (ур.3)", "стоимость за ед. (ур.3)", "стоимость ур.3"])
    c_amt_lvl4 = find_col(["плановая стоимость за ед. (ур.4)", "плановая стоимость (ур.4)", "стоимость за ед. (ур.4)", "стоимость ур.4"])

    c_plan_sum_lvl2 = find_col(["сумма плана (ур.2)", "плановая сумма (ур.2)", "сумма ур.2"])
    c_plan_sum_lvl3 = find_col(["сумма плана (ур.3)", "плановая сумма (ур.3)", "сумма ур.3"])
    c_plan_sum_lvl4 = find_col(["сумма плана (ур.4)", "плановая сумма (ур.4)", "сумма ур.4"])

    c_row_feo_qty = find_col(["количество по фэо"])
    c_row_feo_unit = find_col(["ед. изм. по фэо"])
    c_row_feo_price = find_col(["цена за единицу по фэо", "цена за ед. по фэо"])
    c_row_feo_sum = find_col(["сумма по фэо"])
    c_row_plan_qty = find_col(["плановое количество"])
    c_row_plan_unit = find_col(["ед. изм. плана", "ед. изм."])
    c_row_plan_price = find_col(["плановая цена за единицу", "плановая цена за ед."])
    c_row_plan_sum = find_col(["сумма плана", "плановая сумма"])

    c_item_type = find_col(["товар/услуга/работа", "тип (товар/услуга/работа)", "товар/услуга", "тип позиции"])
    c_comment = find_col(["комментарий", "комментарии"])
    c_need_level = find_col(["нужность"])

    if (
        c_qty is None and c_qty_lvl2 is None and c_qty_lvl3 is None and c_qty_lvl4 is None
        and c_feo_qty_lvl2 is None and c_feo_qty_lvl3 is None and c_feo_qty_lvl4 is None
    ):
        c_qty = find_col(["количество", "кол-во", "qty"])

    c_unit = find_col(["ед. измерения (ур.5)", "ед. изм. (ур.5)", "единица ур.5", "ед. изм", "единица изм", "ед.изм"])
    c_item_price = find_col(["цена за ед. (ур.5)", "цена за ед. ур.5"])
    c_item_amt = find_col([
        "сумма по позиции (ур.5)", "сумма (ур.5)", "сумма ур", "плановая стоимость за ед. (ур.5)",
        "плановая стоимость (ур.5)", "стоимость за ед. (ур.5)", "стоимость ур.5", "сумма плановая",
    ])
    c_code = find_col(["код"])
    c_appendix = find_col(["приложение"])
    c_budget = find_col(["финансирование", "бюджет", "budget"])
    c_active = find_col(["активна", "активен", "active"])

    return {
        "c_subsidy": c_subsidy, "c_lvl2": c_lvl2, "c_lvl3": c_lvl3, "c_lvl4": c_lvl4, "c_lvl4b": c_lvl4b,
        "c_lvl5": c_lvl5, "c_qty": c_qty, "c_unit": c_unit, "c_item_amt": c_item_amt,
        "c_code": c_code, "c_appendix": c_appendix, "c_budget": c_budget, "c_active": c_active,
        "c_qty_lvl2": c_qty_lvl2, "c_qty_lvl3": c_qty_lvl3, "c_qty_lvl4": c_qty_lvl4,
        "c_unit_lvl2": c_unit_lvl2, "c_unit_lvl3": c_unit_lvl3, "c_unit_lvl4": c_unit_lvl4,
        "c_amt_lvl2": c_amt_lvl2, "c_amt_lvl3": c_amt_lvl3, "c_amt_lvl4": c_amt_lvl4,
        "c_feo_qty_lvl2": c_feo_qty_lvl2, "c_feo_qty_lvl3": c_feo_qty_lvl3, "c_feo_qty_lvl4": c_feo_qty_lvl4,
        "c_feo_unit_lvl2": c_feo_unit_lvl2, "c_feo_unit_lvl3": c_feo_unit_lvl3, "c_feo_unit_lvl4": c_feo_unit_lvl4,
        "c_feo_amt_lvl2": c_feo_amt_lvl2, "c_feo_amt_lvl3": c_feo_amt_lvl3, "c_feo_amt_lvl4": c_feo_amt_lvl4,
        "c_feo_sum_lvl2": c_feo_sum_lvl2, "c_feo_sum_lvl3": c_feo_sum_lvl3, "c_feo_sum_lvl4": c_feo_sum_lvl4,
        "c_plan_sum_lvl2": c_plan_sum_lvl2, "c_plan_sum_lvl3": c_plan_sum_lvl3, "c_plan_sum_lvl4": c_plan_sum_lvl4,
        "c_item_price": c_item_price,
        "c_row_feo_qty": c_row_feo_qty, "c_row_feo_unit": c_row_feo_unit,
        "c_row_feo_price": c_row_feo_price, "c_row_feo_sum": c_row_feo_sum,
        "c_row_plan_qty": c_row_plan_qty, "c_row_plan_unit": c_row_plan_unit,
        "c_row_plan_price": c_row_plan_price, "c_row_plan_sum": c_row_plan_sum,
        "c_item_type": c_item_type,
        "c_comment": c_comment,
        "c_need_level": c_need_level,
    }


async def load_feo_import_rows(
    file: Optional[UploadFile],
    source_url: Optional[str],
    sheet_name: Optional[str] = None,
) -> Tuple[List[List[Any]], str, Optional[str]]:
    """Загружает файл (или скачивает по source_url), возвращает:
    (all_rows, upload_filename, target_sheet).

    Защита:
    - безопасное определение имени файла для FeoImportRun;
    - фильтрация листов openpyxl через hasattr(ws, 'iter_rows') (Chartsheet без iter_rows);
    - возврат понятного HTTPException(400, ...) при ошибках разбора или пустых файлах.
    """
    preferred_sheet = None
    # Если передан FastAPI Form(None) дефолтный объект или не-строка, приводим к строке или None
    clean_url = str(source_url).strip() if (source_url is not None and not hasattr(source_url, "default")) else None
    if clean_url:
        from app.services.cloud_spreadsheet import fetch_spreadsheet_from_url
        content, raw_fname, preferred_sheet = await fetch_spreadsheet_from_url(clean_url)
        upload_filename = raw_fname or "cloud_spreadsheet.xlsx"
        fname = upload_filename.lower()
    elif file is not None:
        upload_filename = file.filename or "upload.xlsx"
        fname = upload_filename.lower()
        content = await file.read()
    else:
        raise HTTPException(400, "Необходимо передать файл или публичную ссылку (source_url).")

    wanted_sheet = sheet_name or preferred_sheet

    try:
        if fname.endswith(".xls"):
            if _xlrd_mod is None:
                raise HTTPException(500, "xlrd не установлен")
            wb_xls = _xlrd_mod.open_workbook(file_contents=content)
            ws_names = wb_xls.sheet_names()
            if not ws_names:
                raise HTTPException(400, "Файл не содержит листов")
            target_sheet = wanted_sheet if (wanted_sheet and wanted_sheet in ws_names) else ws_names[0]
            ws_xls = wb_xls.sheet_by_name(target_sheet)
            all_rows = [list(ws_xls.row_values(i)) for i in range(ws_xls.nrows)]
        elif fname.endswith(".pdf"):
            try:
                import pdfplumber
            except ImportError:
                raise HTTPException(500, "pdfplumber не установлен")
            pdf = pdfplumber.open(BytesIO(content))
            all_rows = []
            for page in pdf.pages:
                for t in (page.extract_tables() or []):
                    if t:
                        all_rows.extend([[str(c).strip() if c else "" for c in row] for row in t])
            pdf.close()
            target_sheet = "PDF"
        elif fname.endswith((".docx", ".doc")):
            try:
                from docx import Document as _DDoc
            except ImportError:
                raise HTTPException(500, "python-docx не установлен")
            doc = _DDoc(BytesIO(content))
            all_rows = []
            for table in doc.tables:
                for row in table.rows:
                    all_rows.append([cell.text.strip() for cell in row.cells])
            target_sheet = "Document"
        else:
            if load_workbook is None:
                raise HTTPException(500, "openpyxl не установлен")
            wb = load_workbook(BytesIO(content), data_only=True)
            valid_sheets = [s for s in wb.sheetnames if hasattr(wb[s], "iter_rows")]
            if not valid_sheets:
                wb.close()
                raise HTTPException(400, "Файл не содержит листов с табличными данными")
            target_sheet = wanted_sheet if (wanted_sheet and wanted_sheet in valid_sheets) else valid_sheets[0]
            ws = wb[target_sheet]
            all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
            wb.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Не удалось прочитать файл: {e}")

    return all_rows, upload_filename, target_sheet
