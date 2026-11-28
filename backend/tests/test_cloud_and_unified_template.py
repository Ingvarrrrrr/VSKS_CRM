from __future__ import annotations

import pytest
from fastapi import HTTPException
import io
import openpyxl

from app.services.cloud_spreadsheet import _validate_and_normalize_url
from app.services.unified_template import build_unified_template_bytes
from app.services.historical_fact_import.columns import detect_format_and_header, build_columns


def test_validate_and_normalize_url():
    # Valid urls
    assert _validate_and_normalize_url("https://docs.google.com/spreadsheets/d/123/edit") == "https://docs.google.com/spreadsheets/d/123/edit"
    assert _validate_and_normalize_url("https://disk.yandex.ru/i/abcdef") == "https://disk.yandex.ru/i/abcdef"
    assert _validate_and_normalize_url("https://docs.yandex.ru/docs/view?url=ya-disk-public://123") == "https://docs.yandex.ru/docs/view?url=ya-disk-public://123"

    # Invalid schemes or domains (SSRF protection)
    with pytest.raises(HTTPException) as exc:
        _validate_and_normalize_url("http://docs.google.com/spreadsheets/d/123/edit")
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc:
        _validate_and_normalize_url("https://evil.com/file.xlsx")
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc:
        _validate_and_normalize_url("https://127.0.0.1/x")
    assert exc.value.status_code == 400


def test_unified_template_generation():
    import asyncio
    wb_bytes = asyncio.run(build_unified_template_bytes())
    assert isinstance(wb_bytes, bytes)
    wb = openpyxl.load_workbook(io.BytesIO(wb_bytes))
    expected = [
        "Как выбрать лист",
        "План ФЭО (и факт)",
        "Выгрузка ФЭО (правки)",
        "Факт — 1 колонка",
        "Факт — этапы Да_Нет",
    ]
    assert wb.sheetnames == expected
    assert "Sheet" not in wb.sheetnames
    for name in expected[1:]:
        sheet = wb[name]
        assert sheet.max_row >= 2, f"{name}: too few rows ({sheet.max_row})"
        assert sheet.max_column >= 13, f"{name}: too few columns ({sheet.max_column})"


def test_historical_fact_import_header_row():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ХРО Импорт"
    
    ws.cell(row=1, column=18, value=100000)
    ws.cell(row=2, column=18, value=1)
    ws.cell(row=3, column=5, value="Уровень 2")
    ws.cell(row=3, column=7, value="Плановая позиция")
    ws.cell(row=3, column=18, value="Факт")
    ws.cell(row=3, column=21, value="Оплачено")
    ws.cell(row=3, column=25, value="Правильный статус")
    ws.cell(row=4, column=5, value="Субсидия")
    ws.cell(row=4, column=7, value="Тестовая позиция")
    ws.cell(row=4, column=18, value=5000)
    ws.cell(row=4, column=21, value=5000)
    ws.cell(row=4, column=25, value="Оплачено")

    buf = io.BytesIO()
    wb.save(buf)
    content = buf.getvalue()

    detected = detect_format_and_header(content, "test.xlsx", None)
    assert detected["header_row"] == 3
    cols = build_columns(detected)
    assert any(c.get("field") == "plan_item_name" for c in cols)


def test_feo_preview_with_35_sheets_chartsheet_and_url_mock(monkeypatch):
    """Тест read_preview_sheets и load_feo_import_rows на устойчивость:
    - 35 листов, включая лист 'ХОо по мнению Насти'
    - openpyxl Chartsheet без iter_rows
    - 115+ колонок, значения #VALUE!, #REF!, #N/A, пустые хвосты
    - header_row_offset=4 (5-я строка)
    - работа load_feo_import_rows с file=None и source_url
    """
    from openpyxl import Workbook
    from app.services.import_preview_sheets import read_preview_sheets
    from app.services.feo_import_file_loader import load_feo_import_rows
    from app.services.feo_import_fact_summary import detect_fact_columns_by_header, count_fact_rows

    wb = Workbook()
    # Создаём 35 листов
    for i in range(1, 36):
        name = "ХОо по мнению Насти" if i == 5 else f"Sheet_{i}"
        if i == 1:
            ws = wb.active
            ws.title = name
        else:
            ws = wb.create_sheet(title=name)

        if name == "ХОо по мнению Насти":
            # 4 строки мусора перед строкой заголовка
            for r in range(1, 5):
                ws.append(["Мусор", "#VALUE!", None, "#N/A"])
            # 5-я строка (offset=4) - заголовок с 115+ колонками и блоком "Факт"
            hdr = ["Уровень 2", "Плановая позиция", "Плановое количество", "Плановая цена за ед."]
            # Добавим пустые колонки и блок факта
            while len(hdr) < 50:
                hdr.append(f"Колонка_{len(hdr)+1}")
            hdr.extend(["Правильный статус", "Факт: Количество", "Факт: Цена", "Факт: Сумма", "Оплачено"])
            while len(hdr) < 118:
                hdr.append(f"ДопКолонка_{len(hdr)+1}")
            ws.append(hdr)
            # Строки данных
            row1 = ["Направление 1", "Позиция 1", "10", "1500"]
            while len(row1) < 50:
                row1.append(None)
            row1.extend(["Оплачено", "10", "1500", "15000", "15000"])
            while len(row1) < 118:
                row1.append("#REF!")
            ws.append(row1)

            row2 = ["Направление 2", "Позиция 2", "5", "#VALUE!"]
            while len(row2) < 50:
                row2.append(None)
            row2.extend(["План закупок", "5", "500", "2500", "0"])
            ws.append(row2)
        else:
            ws.append(["Тест", "Данные"])

    # Добавляем Chartsheet в книгу
    wb.create_chartsheet(title="График_Анализ")

    bio = io.BytesIO()
    wb.save(bio)
    file_bytes = bio.getvalue()

    # 1. Проверяем read_preview_sheets
    hints = ("субсидия", "наименован", "уровень", "план", "статус")
    preview_res = read_preview_sheets(file_bytes, "complex_book.xlsx", hints, header_row=5)
    sheets = preview_res["sheets"]
    assert len(sheets) == 35  # Chartsheet корректно отфильтрован!
    nasty_sheet = next(s for s in sheets if s["name"] == "ХОо по мнению Насти")
    assert nasty_sheet["header_row_offset"] == 4
    assert len(nasty_sheet["headers"]) >= 115
    assert "Правильный статус" in nasty_sheet["headers"]

    # 2. Проверяем факт-детекцию и подсчет на широких строках и спецзначениях (#VALUE!, #REF!)
    fact_cols = detect_fact_columns_by_header([str(h).lower() for h in nasty_sheet["headers"]])
    assert fact_cols["c_fact_status"] is not None
    # 2 строки данных: одна 'Оплачено' (факт), одна 'План закупок' (не факт)
    rows_data = [
        ["Направление 1", "Позиция 1"] + [None]*48 + ["Оплачено", "10", "1500", "15000", "15000"] + ["#REF!"]*60,
        ["Направление 2", "Позиция 2"] + [None]*48 + ["План закупок", "5", "500", "2500", "0"],
    ]
    fact_count = count_fact_rows(rows_data, fact_cols["c_fact_status"])
    assert fact_count == 1

    # 3. Проверяем load_feo_import_rows при file=None и source_url
    async def mock_fetch(url):
        return file_bytes, "nasty_remote.xlsx", "ХОо по мнению Насти"

    monkeypatch.setattr("app.services.cloud_spreadsheet.fetch_spreadsheet_from_url", mock_fetch)

    import asyncio
    all_rows, upload_fname, target_sheet = asyncio.run(
        load_feo_import_rows(file=None, source_url="https://docs.google.com/spreadsheets/d/test", sheet_name="ХОо по мнению Насти")
    )
    assert upload_fname == "nasty_remote.xlsx"
    assert target_sheet == "ХОо по мнению Насти"
    assert len(all_rows) == 7  # 4 мусорных + 1 заголовок + 2 данных
    assert len(all_rows[4]) >= 115


def test_unified_template_roundtrip_sheet_extraction(monkeypatch):
    """Проверка round-trip листов ФЭО из Единого шаблона:
    Лист 'План ФЭО (и факт)' и 'Выгрузка ФЭО (правки)' читаются без ошибок
    read_preview_sheets и load_feo_import_rows.
    """
    import asyncio
    from app.services.import_preview_sheets import read_preview_sheets
    from app.services.feo_import_file_loader import load_feo_import_rows

    wb_bytes = asyncio.run(build_unified_template_bytes())
    hints = ("субсидия", "наименован", "уровень", "план")

    # Чтение превью
    preview = read_preview_sheets(wb_bytes, "unified.xlsx", hints)
    names = [s["name"] for s in preview["sheets"]]
    assert "План ФЭО (и факт)" in names
    assert "Выгрузка ФЭО (правки)" in names

    # Чтение конкретного листа ФЭО через load_feo_import_rows с mock fetch
    async def mock_fetch(url):
        return wb_bytes, "unified_template.xlsx", "План ФЭО (и факт)"

    monkeypatch.setattr("app.services.cloud_spreadsheet.fetch_spreadsheet_from_url", mock_fetch)

    rows, fname, target = asyncio.run(
        load_feo_import_rows(file=None, source_url="https://disk.yandex.ru/i/mock", sheet_name="План ФЭО (и факт)")
    )
    assert target == "План ФЭО (и факт)"
    assert len(rows) >= 2
