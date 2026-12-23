# -*- coding: utf-8 -*-
"""Тесты выгрузки стандартной формы АО-1 (.xlsx) и локального МТС-эмбеддера на реальном okpd2.tsv.gz."""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
import gzip
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.okpd2_code import Okpd2Code
from app.models.user import User
from app.routers import accounting_codes as ac_router
from app.services import advance_accounting_codes as ac_service
from app.services.documents.advance_amount import resolve_advance_items_total
from app.services.documents.advance_report_ao1_xlsx import build_advance_report_ao1_xlsx


def _make_user(*, user_id: int = 1, role: str = "employee", org_id: int = 1) -> User:
    u = MagicMock(spec=User)
    u.id = user_id
    u.role = role
    u.position = ""
    u.org_id = org_id
    u.username = f"user_{user_id}"
    u.full_name = "Петров Пётр Петрович"
    u._contour_org_ids = [org_id]
    u._uoa_org_ids = []
    u._active_org_ids = None
    return u


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


def _build_app(fake_db, user_provider) -> FastAPI:
    app = FastAPI()
    app.include_router(ac_router.catalog_router)
    app.include_router(ac_router.purchase_router)

    async def _ov_db():
        yield fake_db

    app.dependency_overrides[get_db] = _ov_db
    app.dependency_overrides[get_current_user] = user_provider
    return app


def test_ao1_xlsx_two_sheets_split_receipts_and_totals_match(monkeypatch):
    """Выгрузка АО-1 (.xlsx): 2 листа, стандартная форма (2 стр. А4, фикс. строки, краткая графа 4)."""
    ctr_shop = SimpleNamespace(
        id=50, name="ООО «Комус»",
        full_name="Общество с ограниченной ответственностью «Комус»", inn="7709876543",
    )
    ev = SimpleNamespace(id=70, name="Форум добровольцев")
    feo_cat = SimpleNamespace(id=80, name="Канцтовары и ГСМ")

    r1 = SimpleNamespace(
        id=901, purchase_id=500, fiscal_document_number=10042,
        receipt_datetime=datetime(2026, 12, 10, 14, 30),
        total_sum=Decimal("3200.00"), seller_name="ООО «Комус»", seller_inn="7709876543",
    )
    it1 = SimpleNamespace(
        id=1, purchase_id=500, receipt_id=901, contractor_id=50, contractor=ctr_shop, contractor_inn="7709876543",
        feo_category_id=80, feo_category=feo_cat, event_id=70, event=ev, product=None,
        item_name="Бумага А4", item_type="товар", unit="пачка",
        quantity=Decimal("2"), unit_price=Decimal("500.00"), total_price=Decimal("1000.00"),
        okpd2_code="17.12.14.119", kosgu_code="346", debit_account="10.06",
    )
    it2 = SimpleNamespace(
        id=2, purchase_id=500, receipt_id=901, contractor_id=50, contractor=ctr_shop, contractor_inn="7709876543",
        feo_category_id=80, feo_category=feo_cat, event_id=70, event=ev, product=None,
        item_name="Стул офисный", item_type="товар", unit="шт.",
        quantity=Decimal("1"), unit_price=Decimal("2200.00"), total_price=Decimal("2200.00"),
        okpd2_code="31.01.11.120", kosgu_code="310", debit_account="10.09",
    )
    it3 = SimpleNamespace(
        id=3, purchase_id=500, receipt_id=None, contractor_id=None, contractor=None, contractor_inn=None,
        feo_category_id=80, feo_category=feo_cat, event_id=None, event=None, product=None,
        item_name="Проезд на такси", item_type="услуга", unit="усл.",
        quantity=Decimal("1"), unit_price=Decimal("650.50"), total_price=Decimal("650.50"),
        okpd2_code="49.32.11.000", kosgu_code="222", debit_account="26",
    )
    purchase = SimpleNamespace(
        id=500, purchase_method="advance", purchase_number=777, registry_number="РЕЕ-2026-00777",
        subsidy_id=10, feo_category_id=80, event_id=70, event=ev,
        subject="Закупка материалов и ГСМ на форум", advance_amount=Decimal("5000.00"),
        contract_date=datetime(2026, 12, 11).date(), procurement_planned_date=None,
        items=[it1, it2, it3],
    )

    expected_total = resolve_advance_items_total(purchase)
    assert expected_total == pytest.approx(3850.50)

    long_org_name = (
        "ВСЕРОССИЙСКАЯ ОБЩЕСТВЕННАЯ МОЛОДЕЖНАЯ ОРГАНИЗАЦИЯ "
        "«ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ» (ВСКС), ТЕСТОВОЕ ПОДРАЗДЕЛЕНИЕ"
    )
    buf = build_advance_report_ao1_xlsx(
        purchase,
        receipts=[r1],
        org_name=long_org_name,
        org_okpo="12345678",
        dept_name="Отдел МТО",
        director_pos="Директор",
        director_fio="Иванов Иван Иванович",
        chief_accountant_fio="Сидорова Анна Петровна",
        accountable_fio="Петров Пётр Петрович",
        accountable_position="Специалист",
        event_names={70: "Форум добровольцев"},
        contractor_names={50: "Общество с ограниченной ответственностью «Комус»"},
        contractor_inns={50: "7709876543"},
        feo_names={80: "Канцтовары и ГСМ"},
    )
    wb = openpyxl.load_workbook(buf, data_only=True)
    assert wb.sheetnames == ["АО-1", "Позиции (для 1С)"]

    ws1 = wb["АО-1"]
    assert ws1.page_setup.orientation == ws1.ORIENTATION_PORTRAIT
    assert ws1.page_setup.fitToWidth == 1
    assert ws1.page_setup.fitToHeight == 2
    assert len(ws1.row_breaks.brk) >= 1
    assert ws1.row_dimensions[3].height >= 42

    joined = "\n".join(str(cell.value) for row in ws1.iter_rows() for cell in row if cell.value is not None)
    assert "0302001" in joined
    assert "12345678" in joined
    assert "АВАНСОВЫЙ ОТЧЕТ" in joined
    assert "Расписка" in joined
    assert "Оборотная сторона формы № АО-1" in joined
    assert "10042" in joined
    assert "Без чека (прочие расходы)" in joined
    assert "Кассовый чек, ООО «Комус»" in joined
    assert "[КОСГУ" not in joined
    assert "Мероприятие:" not in joined

    ws1_rows = list(ws1.iter_rows(values_only=True))
    buh_hdr_idx = next(i for i, row in enumerate(ws1_rows) if row[5] == "Дебет (счет, субсчет)")
    buh_tot_idx = next(i for i, row in enumerate(ws1_rows) if row[5] == "Итого по бухгалтерской записи")
    assert buh_tot_idx - buh_hdr_idx - 1 == 7
    assert float(ws1_rows[buh_tot_idx][7]) == pytest.approx(expected_total)

    num_hdr_idx = next(i for i, row in enumerate(ws1_rows) if row[:9] == (1, 2, 3, 4, 5, 6, 7, 8, 9))
    rev_tot_idx = next(i for i, row in enumerate(ws1_rows) if row[0] == "Итого")
    assert rev_tot_idx - num_hdr_idx - 1 >= 22

    rev_rows = [row for row in ws1_rows if isinstance(row[0], int) and row[8] in ("10.06", "10.09", "26")]
    assert len(rev_rows) == 3
    assert {row[8]: float(row[4]) for row in rev_rows} == {"10.06": 1000.0, "10.09": 2200.0, "26": 650.5}
    assert all("[КОСГУ" not in str(row[3]) and "Мероприятие:" not in str(row[3]) for row in rev_rows)

    rev_total_row = ws1_rows[rev_tot_idx]
    assert float(rev_total_row[4]) == pytest.approx(expected_total)
    assert float(rev_total_row[6]) == pytest.approx(expected_total)

    ws2 = wb["Позиции (для 1С)"]
    ws2_rows = list(ws2.iter_rows(values_only=True))
    assert ws2_rows[0] == (
        "№", "Чек (№ ФД)", "Дата чека", "Контрагент", "ИНН контрагента",
        "Наименование", "Тип", "Ед. изм.", "Кол-во", "Цена", "Сумма",
        "ОКПД2", "КОСГУ", "Счёт дебета", "Мероприятие", "Категория ФЭО",
    )
    assert len(ws2_rows) == 5
    assert ws2_rows[1][11:14] == ("17.12.14.119", "346", "10.06")
    assert ws2_rows[4][0] == "Итого"
    assert float(ws2_rows[4][10]) == pytest.approx(expected_total)

    class _FakeExportDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from purchase_receipts" in sql:
                return _FakeResult([r1])
            return _FakeResult([])

    monkeypatch.setattr(ac_router, "ensure_purchase_visible", AsyncMock(return_value=purchase))
    monkeypatch.setattr(
        ac_router,
        "_load_ao1_metadata",
        AsyncMock(return_value={
            "org_name": "ООО «ВСКС-Тест»", "org_okpo": "12345678", "dept_name": "МТО",
            "director_pos": "Директор", "director_fio": "Иванов И.И.",
            "chief_accountant_fio": "Сидорова А.П.", "accountable_fio": "Петров П.П.",
            "accountable_position": "Специалист", "accountable_tab_number": "",
            "event_names": {70: "Форум добровольцев"},
            "contractor_names": {50: "Общество с ограниченной ответственностью «Комус»"},
            "contractor_inns": {50: "7709876543"}, "feo_names": {80: "Канцтовары и ГСМ"},
        }),
    )

    user = _make_user(role="superadmin")
    app = _build_app(_FakeExportDb(), lambda: user)
    resp = TestClient(app).get("/api/purchases/500/advance-report-ao1.xlsx")
    assert resp.status_code == 200
    assert "spreadsheetml.sheet" in resp.headers["content-type"]
    cd = resp.headers.get("content-disposition", "")
    assert 'filename="AO-1_' in cd
    assert "filename*=UTF-8''" in cd
    wb_http = openpyxl.load_workbook(BytesIO(resp.content), data_only=True)
    assert wb_http.sheetnames == ["АО-1", "Позиции (для 1С)"]


def test_ao1_xlsx_endpoint_without_metadata_mock_and_null_fields(monkeypatch):
    """GET /api/purchases/{id}/advance-report-ao1.xlsx с реальным _load_ao1_metadata и None-полями."""
    r1 = SimpleNamespace(
        id=910, purchase_id=600, fiscal_document_number=None,
        receipt_datetime=None, total_sum=Decimal("1500.00"),
        seller_name=None, seller_inn=None,
    )
    r2 = SimpleNamespace(
        id=911, purchase_id=600, fiscal_document_number=202601,
        receipt_datetime=datetime(2026, 12, 20, 10, 15), total_sum=Decimal("500.00"),
        seller_name="Общество с ограниченной ответственностью «ИНТЕРНЕТ РЕШЕНИЯ»", seller_inn="7704217370",
    )
    it1 = SimpleNamespace(
        id=1, purchase_id=600, receipt_id=910, contractor_id=None, contractor=None, contractor_inn=None,
        feo_category_id=None, feo_category=None, event_id=None, event=None, product=None,
        item_name="Пусковое устройство", item_type="товар", unit=None,
        quantity=Decimal("1"), unit_price=Decimal("1500.00"), total_price=Decimal("1500.00"),
        okpd2_code=None, kosgu_code=None, debit_account=None,
    )
    it2 = SimpleNamespace(
        id=2, purchase_id=600, receipt_id=911, contractor_id=None, contractor=None, contractor_inn=None,
        feo_category_id=None, feo_category=None, event_id=None, event=None, product=None,
        item_name="Доставка", item_type="услуга", unit="усл.",
        quantity=Decimal("1"), unit_price=Decimal("500.00"), total_price=Decimal("500.00"),
        okpd2_code="53.20.11.190", kosgu_code="222", debit_account="26",
    )
    purchase = SimpleNamespace(
        id=600, purchase_method="advance", purchase_number=None, registry_number="РЕЕ-2026-00600",
        subsidy_id=None, feo_category_id=None, event_id=None, event=None,
        subject=None, item_name=None, advance_amount=None,
        contract_date=None, procurement_planned_date=None,
        reimbursement_user_id=None, assigned_user_id=None,
        items=[it1, it2],
    )

    class _FakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from purchase_receipts" in sql:
                return _FakeResult([r1, r2])
            return _FakeResult([])

    monkeypatch.setattr(ac_router, "ensure_purchase_visible", AsyncMock(return_value=purchase))
    user = _make_user(role="superadmin")
    app = _build_app(_FakeDb(), lambda: user)
    resp = TestClient(app).get("/api/purchases/600/advance-report-ao1.xlsx")
    assert resp.status_code == 200
    assert "spreadsheetml.sheet" in resp.headers["content-type"]
    wb = openpyxl.load_workbook(BytesIO(resp.content), data_only=True)
    assert wb.sheetnames == ["АО-1", "Позиции (для 1С)"]
    ws1_txt = "\n".join(str(c.value) for row in wb["АО-1"].iter_rows() for c in row if c.value is not None)
    assert "Кассовый чек, ООО «ИНТЕРНЕТ РЕШЕНИЯ»" in ws1_txt
    ws2_rows = list(wb["Позиции (для 1С)"].iter_rows(values_only=True))
    assert ws2_rows[1][1] == "#910"
    assert ws2_rows[2][6] == "Услуга"
    assert float(ws2_rows[3][10]) == pytest.approx(2000.0)


def test_real_okpd2_tsv_owner_items_no_accelerators_or_garbage(monkeypatch):
    """Проверка на реальном backend/app/data/okpd2.tsv.gz: никаких ускорителей (27.90.11), бобов (01.11) или брёвен (02.40)."""
    ac_service.clear_accounting_codes_cache()
    monkeypatch.delenv("MWS_API_KEY", raising=False)
    monkeypatch.delenv("MTS_LLM_API_KEY", raising=False)
    monkeypatch.delenv("MTS_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    gz_path = Path(__file__).resolve().parents[1] / "app" / "data" / "okpd2.tsv.gz"
    with gzip.open(gz_path, "rt", encoding="utf-8") as fh:
        real_rows = [
            Okpd2Code(code=p[0], name=p[1], section=(p[2] if len(p) > 2 else ""))
            for p in (line.strip().split("\t") for line in fh)
        ]

    class _RealOkpd2Db:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            params = stmt.compile().params
            if "where" not in sql and "from okpd2_codes" in sql:
                return _FakeResult([real_rows[0].code])
            if "okpd2_codes.code =" in sql:
                for v in params.values():
                    if isinstance(v, str):
                        for r in real_rows:
                            if r.code == v:
                                return _FakeResult([r])
                return _FakeResult([])
            like_vals = [str(v).strip("%").lower() for v in params.values() if isinstance(v, str)]
            pref_vals = [v for v in like_vals if v and v[0].isdigit() and not v.startswith(("01.", "02.", "03."))]
            word_vals = [v for v in like_vals if v and not v[0].isdigit()]
            matched = []
            if " and " in sql and word_vals:
                for r in real_rows:
                    if not r.code.startswith(("01.", "02.", "03.")) and all(w in r.name.lower() for w in word_vals):
                        matched.append(r)
            elif pref_vals and not word_vals:
                for r in real_rows:
                    if any(r.code.startswith(p) for p in pref_vals):
                        matched.append(r)
            elif word_vals:
                for r in real_rows:
                    if not r.code.startswith(("01.", "02.", "03.")) and any(w in r.name.lower() for w in word_vals):
                        matched.append(r)
            return _FakeResult(matched[:100])

    db = _RealOkpd2Db()
    c_starter, prov1 = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(
            db,
            "Пусковое устройство для автомобиля Green Keeper 12В, бустер автомобильный, пуско-зарядное устройство, с компрессором",
            "товар",
        )
    )
    c_booster, _ = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(
            db,
            "Пусковое зарядное устройство с компрессором портативное / Бустер автомобильный пусковой с компрессором",
            "товар",
        )
    )
    c_wipers, _ = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(
            db,
            "Восстановитель щеток стеклоочистителя автомобиля, инструмент для ремонта и восстановления резинок дворников, точилка для щеток стеклоочистителя",
            "товар",
        )
    )
    c_delivery, _ = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(db, "Доставка", "товар")
    )

    assert prov1 in ("mts_embedder", "fallback")
    assert c_starter["okpd2_code"] and not c_starter["okpd2_code"].startswith(("27.90.11", "01.", "02."))
    assert c_starter["kosgu_code"] == "346"
    assert c_booster["okpd2_code"] and not c_booster["okpd2_code"].startswith(("27.90.11", "01.", "02."))
    assert c_booster["kosgu_code"] == "346"
    assert c_wipers["okpd2_code"] == "29.31.23.120"
    assert c_wipers["kosgu_code"] == "346"
    assert c_delivery["okpd2_code"] == "53.20.11.190"
    assert c_delivery["kosgu_code"] == "222"
