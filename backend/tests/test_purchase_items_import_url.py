"""test_purchase_items_import_url.py — Tests for cloud spreadsheet URL imports.

Verifies all 5 endpoints:
1. /api/purchases/items/import-preview
2. /api/purchases/items/import-mapped-nopid
3. /api/purchases/{pid}/items/import-mapped
4. /api/purchases/items/import-smart-nopid
5. /api/purchases/{pid}/items/import-smart

Tests work with file=None, source_url (mocked cloud download of multi-sheet workbook),
selecting sheet_name="Второй" and header_row=3.
"""
from io import BytesIO
from decimal import Decimal
import pytest
from unittest.mock import patch
from app.models.purchase import Purchase

try:
    from openpyxl import Workbook
except ImportError:
    Workbook = None


def _make_multi_sheet_workbook() -> bytes:
    """Builds a 2-sheet workbook where the 2nd sheet has 2 header/garbage rows,
    followed by header row on row 3 and data rows."""
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Первый"
    ws1.append(["Вводная инфо"])
    ws1.append(["Не используется"])

    ws2 = wb.create_sheet(title="Второй")
    ws2.append(["Заголовок отчета", "Версия 1"])       # Row 1 (garbage)
    ws2.append(["Дата формирования", "2026-11-28"])     # Row 2 (garbage)
    ws2.append(["Наименование", "Количество", "Цена", "Сумма", "Ед. изм."])  # Row 3 (header_row=3)
    ws2.append(["Ноутбук Asus", 2, 50000, 100000, "шт"])                     # Row 4 (data 1)
    ws2.append(["Мышь беспроводная", 5, 1000, 5000, "шт"])                    # Row 5 (data 2)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_import_preview_with_source_url(client, auth_headers):
    """POST /api/purchases/items/import-preview with file=None and source_url."""
    if Workbook is None:
        pytest.skip("openpyxl не установлен")

    wb_bytes = _make_multi_sheet_workbook()
    test_url = "https://docs.google.com/spreadsheets/d/test_doc_123/edit"

    with patch("app.services.purchase_items_url_loader.fetch_spreadsheet_from_url") as mock_fetch:
        mock_fetch.return_value = (wb_bytes, "test_doc.xlsx", "Второй")

        resp = await client.post(
            "/api/purchases/items/import-preview",
            headers=auth_headers,
            data={"source_url": test_url, "header_row": "3"},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "sheets" in data
        sheet_names = [s["name"] for s in data["sheets"]]
        assert "Первый" in sheet_names
        assert "Второй" in sheet_names

        sheet2 = next(s for s in data["sheets"] if s["name"] == "Второй")
        assert sheet2["header_row_offset"] == 2
        assert "Ноутбук Asus" in str(sheet2["sample"])


@pytest.mark.asyncio
async def test_import_mapped_nopid_with_source_url(client, auth_headers, db_session):
    """POST /api/purchases/items/import-mapped-nopid with file=None and source_url."""
    if Workbook is None:
        pytest.skip("openpyxl не установлен")

    wb_bytes = _make_multi_sheet_workbook()
    test_url = "https://disk.yandex.ru/i/test_yandex_disk_123"

    with patch("app.services.purchase_items_url_loader.fetch_spreadsheet_from_url") as mock_fetch:
        mock_fetch.return_value = (wb_bytes, "cloud_mapped.xlsx", "Второй")

        resp = await client.post(
            "/api/purchases/items/import-mapped-nopid",
            headers=auth_headers,
            data={
                "source_url": test_url,
                "sheet_name": "Второй",
                "header_row": "3",
                "col_item_name": "0",
                "col_quantity": "1",
                "col_unit_price": "2",
                "col_total_price": "3",
                "col_unit": "4",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "items" in data
        assert len(data["items"]) == 2
        names = [it["item_name"] for it in data["items"]]
        assert "Ноутбук Asus" in names
        assert "Мышь беспроводная" in names


@pytest.mark.asyncio
async def test_import_mapped_with_source_url(client, auth_headers, db_session):
    """POST /api/purchases/{pid}/items/import-mapped with file=None, source_url and confirm=False."""
    if Workbook is None:
        pytest.skip("openpyxl не установлен")

    purchase = Purchase(
        item_name="Закупка для проверки mapped URL",
    )
    db_session.add(purchase)
    await db_session.commit()
    await db_session.refresh(purchase)

    wb_bytes = _make_multi_sheet_workbook()
    test_url = "https://docs.google.com/spreadsheets/d/test_mapped_pid/edit"

    with patch("app.services.purchase_items_url_loader.fetch_spreadsheet_from_url") as mock_fetch:
        mock_fetch.return_value = (wb_bytes, "cloud_mapped_pid.xlsx", "Второй")

        resp = await client.post(
            f"/api/purchases/{purchase.id}/items/import-mapped",
            headers=auth_headers,
            data={
                "source_url": test_url,
                "sheet_name": "Второй",
                "header_row": "3",
                "col_item_name": "0",
                "col_quantity": "1",
                "col_unit_price": "2",
                "col_total_price": "3",
                "col_unit": "4",
                "confirm": "false",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "preview" in data
        assert len(data["preview"]) == 2
        names = [it["item_name"] for it in data["preview"]]
        assert "Ноутбук Asus" in names
        assert "Мышь беспроводная" in names


@pytest.mark.asyncio
async def test_import_smart_nopid_with_source_url(client, auth_headers, db_session):
    """POST /api/purchases/items/import-smart-nopid with file=None, source_url, sheet_name and header_row."""
    if Workbook is None:
        pytest.skip("openpyxl не установлен")

    wb_bytes = _make_multi_sheet_workbook()
    test_url = "https://docs.google.com/spreadsheets/d/test_smart_nopid/edit"

    with patch("app.services.purchase_items_url_loader.fetch_spreadsheet_from_url") as mock_fetch:
        mock_fetch.return_value = (wb_bytes, "cloud_smart_nopid.xlsx", "Второй")

        resp = await client.post(
            "/api/purchases/items/import-smart-nopid",
            headers=auth_headers,
            data={
                "source_url": test_url,
                "sheet_name": "Второй",
                "header_row": "3",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "preview" in data
        assert len(data["preview"]) == 2
        assert "sheets" in data
        sheet_names = [s["name"] for s in data["sheets"]]
        assert "Второй" in sheet_names
        names = [it["item_name"] for it in data["preview"]]
        assert any("Ноутбук Asus" in n for n in names)


@pytest.mark.asyncio
async def test_import_smart_with_source_url(client, auth_headers, db_session):
    """POST /api/purchases/{pid}/items/import-smart with file=None, source_url, sheet_name and header_row."""
    if Workbook is None:
        pytest.skip("openpyxl не установлен")

    purchase = Purchase(
        item_name="Закупка для проверки smart URL",
    )
    db_session.add(purchase)
    await db_session.commit()
    await db_session.refresh(purchase)

    wb_bytes = _make_multi_sheet_workbook()
    test_url = "https://docs.google.com/spreadsheets/d/test_smart_pid/edit"

    with patch("app.services.purchase_items_url_loader.fetch_spreadsheet_from_url") as mock_fetch:
        mock_fetch.return_value = (wb_bytes, "cloud_smart_pid.xlsx", "Второй")

        resp = await client.post(
            f"/api/purchases/{purchase.id}/items/import-smart",
            headers=auth_headers,
            data={
                "source_url": test_url,
                "sheet_name": "Второй",
                "header_row": "3",
                "confirm": "false",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert "preview" in data
        assert len(data["preview"]) == 2
        assert "sheets" in data
        names = [it["item_name"] for it in data["preview"]]
        assert any("Ноутбук Asus" in n for n in names)
