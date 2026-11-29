"""Unit tests for import_preview_sheets fast non-blocking reading and merged cells."""
from io import BytesIO
import pytest
from openpyxl import Workbook
from app.services.import_preview_sheets import read_sheet_names, read_full_sheet_rows
from app.services.historical_fact_import.columns import list_sheets


def test_read_sheet_names_xlsx():
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "SheetA"
    ws1["A1"] = "Col1"
    ws2 = wb.create_sheet(title="SheetB")
    ws2["A1"] = "Col2"
    
    bio = BytesIO()
    wb.save(bio)
    content = bio.getvalue()

    names = read_sheet_names(content, "test.xlsx")
    assert names == ["SheetA", "SheetB"]


def test_read_full_sheet_rows_with_merged_and_trim():
    wb = Workbook()
    ws = wb.active
    ws.title = "Main"
    ws["A1"] = "Category"
    ws["B1"] = "Item"
    ws["A2"] = "Cat1"
    ws["B2"] = "Val1"
    # Merge A2:A4
    ws.merge_cells("A2:A4")
    ws["B3"] = "Val2"
    ws["B4"] = "Val3"

    bio = BytesIO()
    wb.save(bio)
    content = bio.getvalue()

    rows = read_full_sheet_rows(content, "test.xlsx", "Main", fill_merged=True)
    assert len(rows) >= 4
    # Check that A3 and A4 received "Cat1" from merged cell A2:A4
    assert rows[1][0] == "Cat1"
    assert rows[2][0] == "Cat1"
    assert rows[3][0] == "Cat1"
    assert rows[2][1] == "Val2"
    assert rows[3][1] == "Val3"


def test_list_sheets_fast():
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "First"
    wb.create_sheet(title="Second")

    bio = BytesIO()
    wb.save(bio)
    content = bio.getvalue()

    res = list_sheets(content, "test.xlsx")
    assert "sheets" in res
    assert len(res["sheets"]) == 2
    assert res["sheets"][0]["name"] == "First"
    assert res["sheets"][0]["rows"] is None
    assert res["sheets"][1]["name"] == "Second"
    assert res["sheets"][1]["rows"] is None


def test_parse_fact_workbook_returns_triple():
    from app.services.historical_fact_import.preview import _parse_fact_workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Факт"
    ws["A1"] = "Наименование"
    ws["B1"] = "Сумма"
    ws["A2"] = "Тест"
    ws["B2"] = 100

    bio = BytesIO()
    wb.save(bio)
    content = bio.getvalue()

    res = _parse_fact_workbook(content, "test.xlsx", None, None, None)
    assert isinstance(res, tuple)
    assert len(res) == 3
    detected, cols, parsed_rows = res
    assert isinstance(detected, dict)
    assert isinstance(cols, (list, dict))
    assert isinstance(parsed_rows, list)

