"""Тесты и генератор примера выгрузки нарастающих показателей по субсидии (3 листа)."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.subsidy_cumulative_excel import (
    SHEET_1_NAME,
    SHEET_2_NAME,
    SHEET_3_NAME,
    build_subsidy_cumulative_excel,
)
from scripts.import_fadm_2026_final import parse_goodsservice_sheet

GOODSSERVICE_2026_PATH = Path(
    r"C:\Users\1\.gemini\antigravity\brain\f48836ef-f1dd-4cb7-a832-e05928b0d2ac\scratch\fadm_2026_goodsservice.xlsx"
)
CUMULATIVE_OUT_PATH = Path(
    r"C:\Users\1\.gemini\antigravity\brain\f48836ef-f1dd-4cb7-a832-e05928b0d2ac\scratch\ФАДМ_2026_нарастающие_показатели.xlsx"
)


def _enrich_categories_from_purchases(parsed: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Определяет item_type каждой категории из реальных закупок GoodsService (при наличии)."""
    weights: Dict[int, Dict[str, float]] = {}
    for pur in parsed["purchases"]:
        cid = int(pur["feo_category_id"])
        raw_t = str(pur.get("item_type") or "").lower()
        t_key = "goods" if "товар" in raw_t else ("services" if "услуг" in raw_t or "работ" in raw_t else None)
        if t_key:
            amt = max(float(pur.get("contracting_amount") or pur.get("planned_amount") or 1.0), 1.0)
            b = weights.setdefault(cid, {})
            b[t_key] = b.get(t_key, 0.0) + amt

    cats_out: List[Dict[str, Any]] = []
    for cat in parsed["categories"]:
        c_copy = dict(cat)
        cid = int(c_copy["id"])
        if not c_copy.get("is_payroll") and weights.get(cid):
            c_copy["item_type"] = max(weights[cid].items(), key=lambda kv: kv[1])[0]
        cats_out.append(c_copy)
    return cats_out


def test_build_subsidy_cumulative_excel_3_sheets_formulas_and_grouping():
    categories = [
        {"id": 1, "parent_id": None, "code": "1", "name": "Оснащение", "level": 1, "annual_plan": 1_000_000.0},
        {"id": 2, "parent_id": 1, "code": "1.1", "name": "Закупка ноутбуков", "level": 2, "annual_plan": 600_000.0, "item_type": "goods"},
        {"id": 3, "parent_id": 1, "code": "1.2", "name": "Ремонт техники", "level": 2, "annual_plan": 400_000.0, "item_type": "services"},
        {"id": 4, "parent_id": None, "code": "2", "name": "Заработная плата", "level": 1, "annual_plan": 200_000.0, "item_type": "payroll"},
    ]
    contracting = {
        2: [100_000.0, 0.0, 50_000.0, 200_000.0, 0.0, 0.0, 100_000.0, 0.0, 0.0, 50_000.0, 0.0, 0.0],
        3: [0.0, 100_000.0, 0.0, 0.0, 150_000.0, 0.0, 0.0, 100_000.0, 0.0, 0.0, 50_000.0, 0.0],
        4: [50_000.0] * 4 + [0.0] * 8,
    }
    payment = {
        2: [50_000.0, 50_000.0, 0.0, 100_000.0, 50_000.0, 0.0, 100_000.0, 0.0, 0.0, 50_000.0, 0.0, 0.0],
        3: [0.0, 80_000.0, 0.0, 0.0, 120_000.0, 0.0, 0.0, 100_000.0, 0.0, 0.0, 50_000.0, 0.0],
        4: [50_000.0] * 4 + [0.0] * 8,
    }

    xlsx = build_subsidy_cumulative_excel("Тестовая субсидия", 2026, categories, contracting, payment)
    wb = openpyxl.load_workbook(BytesIO(xlsx), data_only=False)
    try:
        assert wb.sheetnames == [SHEET_1_NAME, SHEET_2_NAME, SHEET_3_NAME]

        ws1 = wb[SHEET_1_NAME]
        assert ws1.sheet_properties.outlinePr.summaryBelow is False
        assert ws1.auto_filter.ref and ws1.auto_filter.ref.startswith("A3:F")
        labels1 = [ws1.cell(r, 1).value for r in range(4, ws1.max_row + 1)]
        for q_idx in range(1, 5):
            assert f"Q{q_idx} (1 квартал)".replace("1", str(q_idx)) in labels1
        assert "ИТОГО ЗА ГОД" in labels1
        assert "  Товары" in labels1
        assert "  Услуги" in labels1
        assert "  ФОТ" in labels1
        assert ws1.cell(4, 2).value.startswith("=SUM(")
        assert ws1.cell(5, 2).value.startswith("=SUMIF(")
        assert ws1.cell(4, 6).value == "=D4-E4"
        assert ws1.row_dimensions[4].outline_level == 0
        assert ws1.row_dimensions[5].outline_level == 1

        ws2 = wb[SHEET_2_NAME]
        assert ws2.sheet_properties.outlinePr.summaryBelow is False
        assert ws2.auto_filter.ref and ws2.auto_filter.ref.startswith("A3:G")
        assert ws2.row_dimensions[4].outline_level == 0
        assert any((ws2.row_dimensions[r].outline_level or 0) == 2 for r in range(5, ws2.max_row))
        assert str(ws2.cell(4, 3).value).startswith("=SUM(")
        assert str(ws2.cell(5, 3).value).startswith("=SUM(")
        assert ws2.cell(ws2.max_row, 1).value == "ИТОГО ЗА ГОД"

        ws3 = wb[SHEET_3_NAME]
        assert ws3.sheet_properties.outlinePr.summaryBelow is False
        assert ws3.auto_filter.ref and ws3.auto_filter.ref.startswith("A3:M")
        assert [ws3.cell(3, c).value for c in range(1, 14)] == [
            "Код",
            "Мероприятие / Уровень ФЭО",
            "Тип (Товары/Услуги)",
            "План ФЭО, ₽",
            "Контрактация Q1 (нараст.)",
            "Контрактация Q2 (нараст.)",
            "Контрактация Q3 (нараст.)",
            "Контрактация Q4 (нараст.)",
            "Оплата Q1 (нараст.)",
            "Оплата Q2 (нараст.)",
            "Оплата Q3 (нараст.)",
            "Оплата Q4 (нараст.)",
            "Неоплачено по контрактам, ₽",
        ]
        assert str(ws3.cell(4, 4).value).startswith("=SUM(")
        assert ws3.cell(4, 13).value == "=H4-L4"
        b_col = [ws3.cell(r, 2).value for r in range(4, ws3.max_row + 1)]
        assert "ИТОГО Товары" in b_col
        assert "ИТОГО Услуги" in b_col
        assert "ВСЕГО ПО СУБСИДИИ" in b_col
        itogo_goods_row = next(r for r in range(4, ws3.max_row + 1) if ws3.cell(r, 2).value == "ИТОГО Товары")
        assert str(ws3.cell(itogo_goods_row, 4).value).startswith("=SUMIF(")
        assert str(ws3.cell(ws3.max_row, 4).value).startswith("=SUM(")
    finally:
        wb.close()


def test_parent_direct_amounts_preserved_without_loss():
    categories = [
        {"id": 1, "parent_id": None, "name": "Раздел", "level": 1, "planned_budget": 150.0},
        {"id": 2, "parent_id": 1, "name": "Подраздел", "level": 2, "planned_budget": 100.0, "item_type": "goods"},
    ]
    c_map = {1: [150.0] + [0.0] * 11, 2: [100.0] + [0.0] * 11}
    p_map = {1: [120.0] + [0.0] * 11, 2: [80.0] + [0.0] * 11}
    xlsx = build_subsidy_cumulative_excel("Прямые суммы", 2026, categories, c_map, p_map)
    wb = openpyxl.load_workbook(BytesIO(xlsx), data_only=False)
    try:
        ws3 = wb[SHEET_3_NAME]
        names = [str(ws3.cell(r, 2).value or "").strip() for r in range(4, ws3.max_row + 1)]
        assert "Без детализации (Раздел)" in names
        direct_r = next(r for r in range(4, ws3.max_row + 1) if str(ws3.cell(r, 2).value or "").strip() == "Без детализации (Раздел)")
        assert ws3.cell(direct_r, 4).value == pytest.approx(50.0, abs=0.01)
    finally:
        wb.close()


@pytest.mark.asyncio
async def test_cumulative_export_route_registered_and_protected():
    openapi_paths = set(app.openapi()["paths"].keys())
    assert "/api/forecasts/subsidies/{subsidy_id}/cumulative-export.xlsx" in openapi_paths

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/forecasts/subsidies/1/cumulative-export.xlsx")
        assert resp.status_code == 401


@pytest.mark.skipif(not GOODSSERVICE_2026_PATH.is_file(), reason="Файл GoodsService 2026 не найден")
def test_generate_fadm_2026_cumulative_excel_example():
    parsed = parse_goodsservice_sheet(GOODSSERVICE_2026_PATH.read_bytes())
    cats = _enrich_categories_from_purchases(parsed)
    c_by_cat = {int(cid): list(h["contracting_months"]) for cid, h in parsed["history_by_category"].items()}
    p_by_cat = {int(cid): list(h["payment_months"]) for cid, h in parsed["history_by_category"].items()}

    xlsx_bytes = build_subsidy_cumulative_excel(
        "ФАДМ 2026 - финал",
        2026,
        cats,
        c_by_cat,
        p_by_cat,
        values_include_children=True,
    )
    CUMULATIVE_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        CUMULATIVE_OUT_PATH.write_bytes(xlsx_bytes)
        wb_source: Any = CUMULATIVE_OUT_PATH
    except PermissionError:
        wb_source = BytesIO(xlsx_bytes)

    wb = openpyxl.load_workbook(wb_source, data_only=False)
    try:
        assert wb.sheetnames == [SHEET_1_NAME, SHEET_2_NAME, SHEET_3_NAME]
        ws2 = wb[SHEET_2_NAME]
        ws3 = wb[SHEET_3_NAME]

        # Сверка точных сумм листьев с parsed["summary"]
        leaf_plans = [
            float(ws3.cell(r, 4).value or 0.0)
            for r in range(4, ws3.max_row + 1)
            if isinstance(ws3.cell(r, 4).value, (int, float))
        ]
        assert sum(leaf_plans) == pytest.approx(parsed["summary"]["total_planned"], abs=0.05)

        leaf_c_q = [
            float(ws2.cell(r, 3).value or 0.0)
            for r in range(4, ws2.max_row)
            if isinstance(ws2.cell(r, 3).value, (int, float))
        ]
        leaf_p_q = [
            float(ws2.cell(r, 4).value or 0.0)
            for r in range(4, ws2.max_row)
            if isinstance(ws2.cell(r, 4).value, (int, float))
        ]
        assert sum(leaf_c_q) == pytest.approx(parsed["summary"]["total_contracting"], abs=0.05)
        assert sum(leaf_p_q) == pytest.approx(parsed["summary"]["total_payment"], abs=0.05)
    finally:
        wb.close()
