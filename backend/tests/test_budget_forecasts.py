"""Тесты модуля «Прогноз расходов»: парсеры, МТС-эмбеддер, движок расчёта, Excel и роутер."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.budget_forecast import BudgetForecast, BudgetForecastItem
from app.services import semantic_embedder
from app.services.forecast_engine import (
    _enforce_contracting_leads_payment,
    _match_and_calculate_leaf,
    build_forecast_response,
    compute_event_months,
    compute_uniform_months,
    has_balance_warning,
    has_timing_warning,
    recalculate_forecast_items,
    rollup_forecast_groups,
)
from app.services.forecast_excel import build_forecast_excel
from app.services.forecast_history import HistoricalProfileData, blend_category_profile
from app.services.forecast_parsers import parse_crm_feo_excel, parse_fadm_excel

FADM_2027_PATH = Path(
    r"C:\Users\1\Downloads\Telegram Desktop\ФЭО_планируемых_к_реал_мероприятий_п_13_2027_—_копия.xlsx"
)


@pytest.mark.skipif(not FADM_2027_PATH.is_file(), reason="Эталонный файл ФАДМ 2027 не найден на диске")
def test_parse_real_fadm_2027_excel_with_appendices_and_ref_errors():
    raw = FADM_2027_PATH.read_bytes()
    res = parse_fadm_excel(raw, target_year=2027)

    assert res["source_type"] == "fadm_excel"
    assert res["target_year"] == 2027
    assert res["detected_currency_unit"] == "thousand_rub"
    # Сумма 2027 на ФЭО (без #REF! строк 1-2): 820 + 4578.8 + 8500 + 3550 = 17 448.8 тыс. руб = 17 448 800 ₽
    assert res["total_annual_plan"] == pytest.approx(17_448_800.0, abs=0.01)

    by_name = {it["name"]: it for it in res["items"]}
    assert "Заработная плата персонала" in by_name
    assert by_name["Заработная плата персонала"]["annual_plan"] == 0.0
    assert by_name["Заработная плата персонала"]["item_type"] == "payroll"

    # Приложение 2 подтянулось под пункт 4 (в рублях!)
    assert "Бензин" in by_name
    assert by_name["Бензин"]["annual_plan"] == pytest.approx(800_000.0, abs=0.01)
    assert by_name["Бензин"]["source_sheet"] == "Приложение 2"
    assert by_name["Ремонт техники"]["annual_plan"] == pytest.approx(2_700_000.0, abs=0.01)
    assert any(it["source_sheet"] == "Приложение 3" for it in res["items"])
    assert any(it["source_sheet"] == "Приложение 4" for it in res["items"])

    # Проверяем 2028 (Приложение 3 = 4 000 000 ₽) и 2029 (Приложение 4 = 2 439 200 ₽)
    res_2028 = parse_fadm_excel(raw, target_year=2028)
    assert res_2028["total_annual_plan"] == pytest.approx(14_900_300.0, abs=0.01)
    p3_2028 = [it for it in res_2028["items"] if it["source_sheet"] == "Приложение 3" and it["code"].startswith("5.1.")]
    assert sum(it["annual_plan"] for it in p3_2028) == pytest.approx(4_000_000.0, abs=0.01)

    res_2029 = parse_fadm_excel(raw, target_year=2029)
    assert res_2029["total_annual_plan"] == pytest.approx(13_341_300.0, abs=0.01)
    p4_2029 = [it for it in res_2029["items"] if it["source_sheet"] == "Приложение 4"]
    assert sum(it["annual_plan"] for it in p4_2029) == pytest.approx(2_439_200.0, abs=0.01)


def test_parse_crm_feo_excel():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Категории ФЭО"
    ws.append(["Уровень 2", "Уровень 3", "Наименование позиции", "Тип позиции (Товар/Услуга)", "Плановая сумма"])
    ws.append(["Транспорт", "Топливо", "Бензин АИ-95", "Товар", 500000])
    ws.append(["Связь", "Интернет", "Услуги доступа в интернет", "Услуга", 120000])
    buf = BytesIO()
    wb.save(buf)
    wb.close()

    res = parse_crm_feo_excel(buf.getvalue())
    assert res["source_type"] == "crm_feo_excel"
    assert res["total_annual_plan"] == pytest.approx(620_000.0, abs=0.01)
    leaves = [it for it in res["items"] if not it["is_group"]]
    assert len(leaves) == 2
    assert leaves[0]["item_type"] == "goods"
    assert leaves[1]["item_type"] == "services"


def test_semantic_embedder_matching_and_fallback(monkeypatch):
    candidates = [
        {"id": 10, "name": "ГСМ и топливо для автотранспорта"},
        {"id": 20, "name": "Авиа/жд билеты и проезд"},
        {"id": 30, "name": "Гостиницы и проживание"},
        {"id": 40, "name": "Канцелярские товары и бумага"},
    ]

    vecs = semantic_embedder.embed_texts(["Бензин", "ГСМ и топливо"])
    assert len(vecs) == 2
    assert len(vecs[0]) > 10

    m_fuel = semantic_embedder.match_best("Бензин", candidates, top_k=3)
    assert m_fuel[0]["id"] == 10

    m_tickets = semantic_embedder.match_best(
        "Оказание услуг по транспортировке сотрудников и добровольцев ВСКС",
        candidates,
        top_k=3,
    )
    assert m_tickets[0]["id"] == 20

    # Проверка fallback-режима без трансформера
    monkeypatch.setitem(semantic_embedder._BACKEND_STATE, "initialized", True)
    monkeypatch.setitem(semantic_embedder._BACKEND_STATE, "mode", "fallback")
    m_fuel_fb = semantic_embedder.match_best("Бензин", candidates, top_k=2)
    assert m_fuel_fb[0]["id"] == 10

    assert semantic_embedder.classify_feo_item("Заработная плата персонала") == ("payroll", "uniform")
    assert semantic_embedder.classify_feo_item("Бензин") == ("goods", "history")
    assert semantic_embedder.classify_feo_item("Проведение слета добровольцев") == ("services", "event")


def test_multi_year_weighted_blending_and_zero_tail_protection():
    data = HistoricalProfileData(
        subsidies=[
            {"id": 1, "name": "Субсидия 2025", "year": 2025, "weight": 0.4},
            {"id": 2, "name": "Субсидия 2026 (неполный год)", "year": 2026, "weight": 0.6},
        ],
        category_meta={
            101: {"id": 101, "subsidy_id": 1, "year": 2025, "name": "ГСМ"},
            201: {"id": 201, "subsidy_id": 2, "year": 2026, "name": "ГСМ"},
        },
        # 2025: равномерно весь год (12 мес.), 2026: только янв-июнь, дальше нулевой хвост
        contracting_by_sub_cat={
            1: {101: [100.0] * 12},
            2: {201: [200.0] * 6 + [0.0] * 6},
        },
        payment_by_sub_cat={
            1: {101: [0.0] * 2 + [100.0] * 10},
            2: {201: [0.0] * 2 + [200.0] * 4 + [0.0] * 6},
        },
        last_active_contract_month={1: 11, 2: 5},
        last_active_payment_month={1: 11, 2: 5},
    )

    c_prof = blend_category_profile(data, [101], "contracting")
    p_prof = blend_category_profile(data, [101], "payment")

    assert sum(c_prof) == pytest.approx(1.0, abs=1e-6)
    assert sum(p_prof) == pytest.approx(1.0, abs=1e-6)
    # Вторая половина года (июль-декабрь) НЕ обнуляется из-за неполного 2026 года
    assert c_prof[10] > 0.04
    assert p_prof[0] == 0.0
    assert p_prof[10] > 0.05


def test_engine_modes_warnings_and_by_period():
    now = datetime.now(timezone.utc)
    forecast = BudgetForecast(
        id=1, org_id=1, created_by_id=1, name="Тест 2027", target_year=2027,
        source_type="fadm_excel", source_subsidy_ids=[], year_weights={}, exclude_payroll=True,
        created_at=now, updated_at=now,
    )
    c_evt, p_evt = compute_event_months(1_000_000.0, event_quarter=2, advance_percent=30.0, payment_lag_months=2)
    assert c_evt[3] == 1_000_000.0
    assert p_evt[3] == 300_000.0
    assert p_evt[5] == 700_000.0
    assert not has_balance_warning(1_000_000.0, c_evt, p_evt)
    assert not has_timing_warning(c_evt, p_evt)

    # Искусственный кассовый разрыв (оплата раньше контрактации) и небаланс
    bad_c = [0.0] * 12
    bad_c[5] = 500_000.0
    bad_p = [0.0] * 12
    bad_p[1] = 400_000.0
    assert has_balance_warning(500_000.0, bad_c, bad_p) is True
    assert has_timing_warning(bad_c, bad_p) is True

    grp = BudgetForecastItem(
        id=1, forecast_id=1, parent_id=None, sort_order=1, code="1", name="Раздел",
        level=1, is_group=True, item_type="services", annual_plan=Decimal("0"), mode="history",
        matched_category_ids=[], matched_category_names=[], contracting_months=[0.0]*12, payment_months=[0.0]*12,
    )
    it_evt = BudgetForecastItem(
        id=2, forecast_id=1, parent_id=1, sort_order=2, code="1.1", name="Слет",
        level=2, is_group=False, item_type="services", annual_plan=Decimal("1000000"), mode="event",
        matched_category_ids=[], matched_category_names=[], contracting_months=c_evt, payment_months=p_evt,
    )
    it_pr = BudgetForecastItem(
        id=3, forecast_id=1, parent_id=1, sort_order=3, code="1.2", name="Зарплата",
        level=2, is_group=False, item_type="payroll", annual_plan=Decimal("600000"), mode="uniform",
        matched_category_ids=[], matched_category_names=[],
        contracting_months=[0.0]*12, payment_months=[0.0]*12,
    )
    items = [grp, it_evt, it_pr]
    rollup_forecast_groups(items, exclude_payroll=True)
    resp = build_forecast_response(forecast, items)

    assert resp["summary"]["total_annual_plan"] == pytest.approx(1_000_000.0, abs=0.01)
    assert resp["summary"]["contracting_quarters"] == [0.0, 1_000_000.0, 0.0, 0.0]
    assert resp["summary"]["payment_quarters"] == [0.0, 1_000_000.0, 0.0, 0.0]
    assert resp["summary"]["by_type"]["payroll"]["annual_plan"] == 0.0
    assert len(resp["by_period"]) == 4
    assert len(resp["by_period"][1]["months"]) == 3
    assert resp["by_period"][1]["months"][0]["items"][0]["cumulative_gap"] == pytest.approx(700_000.0, abs=0.01)


def test_excel_export_6_sheets_formulas_and_outline_grouping():
    now = datetime.now(timezone.utc)
    forecast = BudgetForecast(
        id=7, org_id=1, created_by_id=1, name="ВСКС 2027", target_year=2027,
        source_type="fadm_excel", source_subsidy_ids=[11], year_weights={"2026": 1.0}, exclude_payroll=False,
        created_at=now, updated_at=now,
    )
    grp = BudgetForecastItem(
        id=10, forecast_id=7, parent_id=None, sort_order=1, code="4", name="Оснащение штаба",
        level=1, is_group=True, item_type="goods", annual_plan=Decimal("1800000"), mode="history",
        matched_category_ids=[], matched_category_names=[], contracting_months=[0.0]*12, payment_months=[0.0]*12,
    )
    ch1 = BudgetForecastItem(
        id=11, forecast_id=7, parent_id=10, sort_order=2, code="4.1", name="Бензин",
        level=2, is_group=False, item_type="goods", annual_plan=Decimal("1200000"), mode="uniform",
        matched_category_ids=[5], matched_category_names=["ГСМ"], match_confidence=0.92,
        match_reason="Синоним: топливо",
        contracting_months=compute_uniform_months(1_200_000.0),
        payment_months=compute_uniform_months(1_200_000.0),
    )
    sub_grp = BudgetForecastItem(
        id=12, forecast_id=7, parent_id=10, sort_order=3, code="4.2", name="Обслуживание",
        level=2, is_group=True, item_type="services", annual_plan=Decimal("600000"), mode="uniform",
        matched_category_ids=[], matched_category_names=[], contracting_months=[0.0]*12, payment_months=[0.0]*12,
    )
    ch2 = BudgetForecastItem(
        id=13, forecast_id=7, parent_id=12, sort_order=4, code="4.2.1", name="Ремонт техники",
        level=3, is_group=False, item_type="services", annual_plan=Decimal("600000"), mode="uniform",
        matched_category_ids=[6], matched_category_names=["ТО"], match_confidence=0.88,
        match_reason="Синоним: ремонт",
        contracting_months=compute_uniform_months(600_000.0),
        payment_months=compute_uniform_months(600_000.0),
    )
    items = [grp, ch1, sub_grp, ch2]
    rollup_forecast_groups(items, exclude_payroll=False)
    bundle = build_forecast_response(
        forecast, items, source_subsidies=[{"id": 11, "name": "Субсидия 2026", "year": 2026, "weight": 1.0}],
    )

    xlsx_bytes = build_forecast_excel(bundle)
    wb = openpyxl.load_workbook(BytesIO(xlsx_bytes), data_only=False)
    assert wb.sheetnames == [
        "Сводная",
        "Мероприятия (нараст.)",
        "Уровни ФЭО (нараст.)",
        "По статьям ФЭО",
        "По кварталам и месяцам",
        "База и обоснование",
    ]

    ws_sum = wb["Сводная"]
    assert ws_sum.sheet_properties.outlinePr.summaryBelow is False
    assert ws_sum.sheet_properties.pageSetUpPr.fitToPage is True
    assert ws_sum.page_setup.orientation == ws_sum.ORIENTATION_LANDSCAPE
    assert ws_sum.page_setup.fitToWidth == 1
    assert ws_sum.page_setup.fitToHeight == 1
    assert [ws_sum.cell(3, c).value for c in range(1, 7)] == [
        "Период (Квартал / Месяц)",
        "Контрактация за период, ₽",
        "Оплата за период, ₽",
        "Контрактация (нарастающим), ₽",
        "Оплата (нарастающим), ₽",
        "Неоплачено по контрактам, ₽",
    ]
    assert ws_sum.cell(23, 1).value == "Нарастающим по кварталам в разрезе Товары / Услуги"
    assert ws_sum.cell(25, 1).value == "Q1 (1 квартал)"
    assert ws_sum.row_dimensions[25].outline_level == 0
    assert str(ws_sum.cell(25, 2).value).startswith("=SUM(")
    assert ws_sum.cell(26, 1).value == "  Товары"
    assert ws_sum.cell(27, 1).value == "  Услуги"
    assert ws_sum.row_dimensions[26].outline_level == 1
    assert ws_sum.row_dimensions[27].outline_level == 1
    assert str(ws_sum.cell(26, 2).value).startswith("=SUMIF('Мероприятия (нараст.)'!")
    assert str(ws_sum.cell(27, 2).value).startswith("=SUMIF('Мероприятия (нараст.)'!")

    ws_ev = wb["Мероприятия (нараст.)"]
    assert ws_ev.sheet_properties.outlinePr.summaryBelow is False
    assert ws_ev.cell(4, 1).value == "Q1 (1 квартал)"
    assert ws_ev.row_dimensions[4].outline_level == 0
    assert str(ws_ev.cell(4, 3).value).startswith("=SUM(")
    assert ws_ev.cell(4, 7).value == "=E4-F4"
    ev_outlines = {ws_ev.row_dimensions[r].outline_level or 0 for r in range(4, ws_ev.max_row)}
    assert {0, 1, 2, 3}.issubset(ev_outlines)
    assert ws_ev.cell(ws_ev.max_row, 1).value == "ИТОГО ЗА ГОД"
    assert str(ws_ev.cell(ws_ev.max_row, 3).value).startswith("=SUM(")

    ws_lvl = wb["Уровни ФЭО (нараст.)"]
    assert ws_lvl.sheet_properties.outlinePr.summaryBelow is False
    assert [ws_lvl.cell(3, c).value for c in range(1, 5)] == [
        "Код", "Мероприятие / Уровень ФЭО", "Тип", "План ФЭО, ₽",
    ]
    assert ws_lvl.cell(4, 13).value == "=H4-L4"
    assert str(ws_lvl.cell(4, 4).value).startswith("=SUM(")
    lvl_col_b = [ws_lvl.cell(r, 2).value for r in range(4, ws_lvl.max_row + 1)]
    assert "ИТОГО Товары" in lvl_col_b
    assert "ИТОГО Услуги" in lvl_col_b
    assert "ВСЕГО ПО ПРОГНОЗУ" in lvl_col_b
    itogo_g_r = next(r for r in range(4, ws_lvl.max_row + 1) if ws_lvl.cell(r, 2).value == "ИТОГО Товары")
    assert str(ws_lvl.cell(itogo_g_r, 4).value).startswith("=SUMIF(")
    assert str(ws_lvl.cell(ws_lvl.max_row, 4).value).startswith("=SUM(")

    ws1 = wb["По статьям ФЭО"]
    r_all_c = next(r for r in range(4, ws1.max_row + 1) if ws1.cell(r, 2).value == "ВСЕГО ПО ПРОГНОЗУ" and ws1.cell(r, 4).value == "Контрактация")
    r_all_p = next(r for r in range(4, ws1.max_row + 1) if ws1.cell(r, 2).value == "ВСЕГО ПО ПРОГНОЗУ" and ws1.cell(r, 4).value == "Оплата")

    sum_labels = [ws_sum.cell(r, 1).value for r in range(4, 21)]
    for q_idx in range(1, 5):
        assert f"Q{q_idx} ({q_idx} квартал)" in sum_labels
    assert sum_labels[-1] == "ИТОГО ЗА ГОД"

    month_rows = [r for r in range(4, 20) if (ws_sum.row_dimensions[r].outline_level or 0) == 1]
    assert len(month_rows) == 12
    expected_cols = ["F", "G", "H", "J", "K", "L", "N", "O", "P", "R", "S", "T"]
    for m_idx, r in enumerate(month_rows):
        col_let = expected_cols[m_idx]
        assert ws_sum.cell(r, 2).value == f"='По статьям ФЭО'!{col_let}{r_all_c}"
        assert ws_sum.cell(r, 3).value == f"='По статьям ФЭО'!{col_let}{r_all_p}"
        if m_idx == 0:
            assert ws_sum.cell(r, 4).value == f"=B{r}"
            assert ws_sum.cell(r, 5).value == f"=C{r}"
        else:
            prev_r = month_rows[m_idx - 1]
            assert ws_sum.cell(r, 4).value == f"=D{prev_r}+B{r}"
            assert ws_sum.cell(r, 5).value == f"=E{prev_r}+C{r}"
        assert ws_sum.cell(r, 6).value == f"=D{r}-E{r}"

    for q_row in (4, 8, 12, 16):
        assert str(ws_sum.cell(q_row, 2).value).startswith("=SUM(")
        assert str(ws_sum.cell(q_row, 3).value).startswith("=SUM(")
        assert ws_sum.cell(q_row, 4).value == f"=D{q_row + 3}"
        assert ws_sum.cell(q_row, 5).value == f"=E{q_row + 3}"
        assert ws_sum.cell(q_row, 6).value == f"=D{q_row}-E{q_row}"
    assert ws_sum.cell(20, 2).value == "=B4+B8+B12+B16"
    assert ws_sum.cell(20, 3).value == "=C4+C8+C12+C16"
    assert ws_sum.cell(20, 4).value == "=D19"
    assert ws_sum.cell(20, 5).value == "=E19"
    assert ws_sum.cell(20, 6).value == "=D20-E20"
    assert ws1.sheet_properties.outlinePr.summaryBelow is False
    assert ws1.sheet_properties.outlinePr.summaryRight is True
    assert any(
        isinstance(ws1.cell(r, c).value, str) and ws1.cell(r, c).value.startswith("=SUM(")
        for r in range(1, ws1.max_row + 1)
        for c in range(1, ws1.max_column + 1)
    )
    assert any(
        (ws1.row_dimensions[r].outline_level or 0) > 0
        for r in range(4, ws1.max_row + 1)
    )
    assert any(
        (ws1.column_dimensions[col].outline_level or 0) > 0
        for col in ("F", "G", "H", "J", "K", "L")
    )
    assert ws1.auto_filter.ref and ws1.auto_filter.ref.startswith("A3:W")

    payment_rows = [r for r in range(4, ws1.max_row + 1) if ws1.cell(r, 4).value == "Оплата"]
    assert len(payment_rows) > 0
    for r in payment_rows:
        assert str(ws1.cell(r, 2).value or "").strip() != ""
        assert str(ws1.cell(r, 3).value or "").strip() != ""
    # Для строк статей (групп и позиций) колонки A, B, C на строке «Оплата» совпадают с «Контрактация»
    assert ws1.cell(5, 4).value == "Оплата"
    assert ws1.cell(5, 1).value == ws1.cell(4, 1).value == "4"
    assert ws1.cell(5, 2).value == ws1.cell(4, 2).value == "Оснащение штаба"
    assert ws1.cell(5, 3).value == ws1.cell(4, 3).value == "Товары"
    assert ws1.cell(7, 4).value == "Оплата"
    assert ws1.cell(7, 1).value == ws1.cell(6, 1).value == "4.1"
    assert ws1.cell(7, 2).value == ws1.cell(6, 2).value == "  Бензин"
    assert ws1.cell(7, 3).value == ws1.cell(6, 3).value == "Товары"

    ws2 = wb["По кварталам и месяцам"]
    assert ws2.auto_filter.ref and ws2.auto_filter.ref.startswith("A3:F")
    assert any(
        isinstance(ws2.cell(r, c).value, str) and ws2.cell(r, c).value.startswith("=SUM(")
        for r in range(1, ws2.max_row + 1)
        for c in range(1, ws2.max_column + 1)
    )
    assert any(
        (ws2.row_dimensions[r].outline_level or 0) > 0
        for r in range(4, ws2.max_row + 1)
    )
    wb.close()


@pytest.mark.asyncio
async def test_router_routes_registered_and_protected():
    openapi_paths = set(app.openapi()["paths"].keys())
    expected = {
        "/api/forecasts",
        "/api/forecasts/preview-upload",
        "/api/forecasts/{forecast_id}",
        "/api/forecasts/{forecast_id}/items/{item_id}",
        "/api/forecasts/{forecast_id}/recalculate",
        "/api/forecasts/{forecast_id}/export.xlsx",
    }
    assert expected.issubset(openapi_paths)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        r = await ac.get("/api/forecasts")
        assert r.status_code == 401
        r2 = await ac.post("/api/forecasts/preview-upload")
        assert r2.status_code == 401


def test_auto_calculation_enforces_contracting_leads_payment():
    # Прямая проверка _enforce_contracting_leads_payment с некратными суммами
    c_raw = [0.0, 0.0, 0.0, 100_000.01, 233_333.32, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    p_raw = [111_111.11, 111_111.11, 0.0, 0.0, 111_111.11, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    fixed = _enforce_contracting_leads_payment(c_raw, p_raw)
    assert sum(fixed) == pytest.approx(sum(p_raw), abs=0.001)
    for m in range(12):
        assert sum(fixed[:m + 1]) >= sum(p_raw[:m + 1]) - 1e-6

    # Историческая ситуация: в базе 2026 оплата прошла в Q1 (янв-фев), а контрактация в Q2 (апр-май)
    history = HistoricalProfileData(
        subsidies=[{"id": 1, "name": "База 2026", "year": 2026, "weight": 1.0}],
        category_meta={
            101: {"id": 101, "subsidy_id": 1, "year": 2026, "name": "Оказание услуг связи"},
        },
        candidates=[{"id": 101, "subsidy_id": 1, "year": 2026, "name": "Оказание услуг связи"}],
        contracting_by_sub_cat={1: {101: [0.0, 0.0, 0.0, 400.0, 600.0] + [0.0] * 7}},
        payment_by_sub_cat={1: {101: [300.0, 200.0, 0.0, 250.0, 250.0] + [0.0] * 7}},
        last_active_contract_month={1: 4},
        last_active_payment_month={1: 4},
    )
    now = datetime.now(timezone.utc)
    forecast = BudgetForecast(
        id=9, org_id=1, created_by_id=1, name="Тест сдвига контрактации", target_year=2027,
        source_type="fadm_excel", source_subsidy_ids=[1], year_weights={"2026": 1.0}, exclude_payroll=False,
        created_at=now, updated_at=now,
    )
    grp = BudgetForecastItem(
        id=1, forecast_id=9, parent_id=None, sort_order=1, code="1", name="Услуги",
        level=1, is_group=True, item_type="services", annual_plan=Decimal("0"), mode="history",
        matched_category_ids=[], matched_category_names=[], contracting_months=[0.0] * 12, payment_months=[0.0] * 12,
    )
    leaf_hist = BudgetForecastItem(
        id=2, forecast_id=9, parent_id=1, sort_order=2, code="1.1", name="Услуги связи",
        level=2, is_group=False, item_type="services", annual_plan=Decimal("333333.33"), mode="history",
        matched_category_ids=[101], matched_category_names=["Оказание услуг связи"],
        contracting_months=[0.0] * 12, payment_months=[0.0] * 12,
    )
    leaf_manual = BudgetForecastItem(
        id=3, forecast_id=9, parent_id=None, sort_order=3, code="2", name="Ручная строка",
        level=1, is_group=False, item_type="goods", annual_plan=Decimal("100000"), mode="manual",
        matched_category_ids=[], matched_category_names=[],
        contracting_months=[0.0, 0.0, 0.0, 100000.0] + [0.0] * 8,
        payment_months=[50000.0, 0.0, 0.0, 50000.0] + [0.0] * 8,
    )
    for it in (leaf_hist, leaf_manual):
        _match_and_calculate_leaf(it, history, {}, exclude_payroll=False, rematch=False)
    rollup_forecast_groups([grp, leaf_hist], exclude_payroll=False)

    # Авторасчёт: cum_contracting >= cum_payment во всех 12 месяцах, timing_warning отсутствует
    resp_auto = build_forecast_response(forecast, [grp, leaf_hist])
    assert resp_auto["summary"]["timing_warning"] is False
    assert resp_auto["items"][0]["timing_warning"] is None
    assert resp_auto["items"][1]["timing_warning"] is None
    tot_c = resp_auto["summary"]["contracting_months"]
    tot_p = resp_auto["summary"]["payment_months"]
    assert sum(tot_c) == pytest.approx(333_333.33, abs=0.01)
    assert sum(tot_p) == pytest.approx(333_333.33, abs=0.01)
    for m in range(12):
        assert sum(tot_c[:m + 1]) >= sum(tot_p[:m + 1]) - 1e-6

    # Ручной ввод (manual) НЕ перезаписывается и сохраняет timing_warning
    assert has_timing_warning(leaf_manual.contracting_months, leaf_manual.payment_months) is True
