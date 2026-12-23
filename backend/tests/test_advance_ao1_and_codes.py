# -*- coding: utf-8 -*-
"""Тесты CL-52: справочники кодов, автоподбор (LLM МТС + fallback), правка бухгалтером и Excel АО-1."""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.okpd2_code import Okpd2Code
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt
from app.models.user import User
from app.routers import accounting_codes as ac_router
from app.routers import okpd2 as okpd2_router
from app.schemas.purchases import PurchaseItemCreate, PurchaseItemOut
from app.services import advance_accounting_codes as ac_service
from app.services.documents.advance_amount import resolve_advance_items_total
from app.services.documents.advance_report_ao1_xlsx import build_advance_report_ao1_xlsx
from app.services.item_types import infer_item_type_from_name
from app.services.purchase_serializers import _item_to_out


def _make_user(*, user_id: int = 1, role: str = "employee", position: str = "", org_id: int = 1) -> User:
    u = MagicMock(spec=User)
    u.id = user_id
    u.role = role
    u.position = position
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


def test_model_schema_serializer_include_accounting_codes():
    """PurchaseItem, схемы и сериализатор поддерживают okpd2_code/kosgu_code/debit_account/codes_locked_by_user."""
    cols = PurchaseItem.__table__.columns
    for name in ("okpd2_code", "kosgu_code", "debit_account", "codes_locked_by_user"):
        assert name in cols

    payload = PurchaseItemCreate(
        item_name="Бумага",
        okpd2_code="17.12.14.119",
        kosgu_code="346",
        debit_account="10.06",
        codes_locked_by_user=True,
    )
    assert payload.okpd2_code == "17.12.14.119"
    assert payload.kosgu_code == "346"
    assert payload.debit_account == "10.06"
    assert payload.codes_locked_by_user is True

    out = PurchaseItemOut(id=1, item_name="Бумага", kosgu_code="346", debit_account="10.06")
    assert out.kosgu_code == "346"

    item_ns = SimpleNamespace(
        id=10, wish_item_id=None, from_plan=False, product_id=None, product=None,
        item_name="Бумага", item_type="товар", quantity=Decimal("1"), unit="шт.",
        unit_price=Decimal("100"), total_price=Decimal("100"), final_unit_price=None,
        final_total=None, planned_quantity=None, planned_unit_price=None, planned_total=None,
        country_origin=None, contractor_id=None, contractor_inn=None, contractor_name=None,
        contractor=None, match_confirmed=True, receipt_id=None, vat_rate=None, vat_amount=None,
        total_with_vat=None, vat_on_top=None, feo_planned_item_id=None, feo_category_id=None,
        over_plan=False, needed_date=None, accepted_name=None, accepted_quantity=None,
        accepted_unit=None, tz_description=None, extra_attrs={}, item_form=None,
        split_column_key=None, event_id=None, event=None,
        okpd2_code="17.12.14.119", kosgu_code="346", debit_account="10.06", codes_locked_by_user=True,
    )
    ser = _item_to_out(item_ns)
    assert ser.okpd2_code == "17.12.14.119"
    assert ser.kosgu_code == "346"
    assert ser.debit_account == "10.06"
    assert ser.codes_locked_by_user is True


def test_accounting_codes_catalog_endpoint():
    """GET /api/accounting-codes/catalog возвращает непустые КОСГУ (209н) и план счетов (94н)."""
    user = _make_user(role="employee")
    fake_db = MagicMock()
    app = _build_app(fake_db, lambda: user)

    resp = TestClient(app).get("/api/accounting-codes/catalog")
    assert resp.status_code == 200
    data = resp.json()

    kosgu_codes = {row["code"]: row for row in data["kosgu"]}
    debit_codes = {row["code"]: row for row in data["debit_accounts"]}

    for required_k in ("211", "221", "222", "225", "226", "310", "341", "342", "343", "344", "345", "346", "349"):
        assert required_k in kosgu_codes
        assert kosgu_codes[required_k]["name"]
        assert kosgu_codes[required_k]["item_type"] in ("goods", "service", "any")
        assert kosgu_codes[required_k]["group"]

    for required_d in ("10.01", "10.03", "10.06", "10.09", "20", "26", "41.01", "44.01", "60.01", "71.01", "86", "91.02", "97"):
        assert required_d in debit_codes
        assert debit_codes[required_d]["name"]
        assert debit_codes[required_d]["group"]


def test_autofill_fallback_llm_mock_and_locked_protection(monkeypatch):
    """Автоподбор: fallback, мок LLM МТС + валидация okpd2_codes, защита codes_locked_by_user."""
    ac_service.clear_accounting_codes_cache()

    okpd2_rows = [
        Okpd2Code(code="17.12.14.119", name="Бумага для офисной техники прочая", section="C"),
        Okpd2Code(code="19.20.21.110", name="Бензин автомобильный с октановым числом 92-95", section="C"),
        Okpd2Code(code="49.39.39.000", name="Услуги по перевозке пассажиров прочие", section="H"),
    ]
    okpd2_map = {r.code: r for r in okpd2_rows}

    it_paper = SimpleNamespace(
        id=11, purchase_id=101, item_name="Бумага офисная А4 80 г/м2", item_type="товар",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    it_fuel = SimpleNamespace(
        id=12, purchase_id=101, item_name="Бензин АИ-95", item_type="товар",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    it_locked = SimpleNamespace(
        id=13, purchase_id=101, item_name="Такси до вокзала", item_type="услуга",
        okpd2_code="49.39.39.000", kosgu_code="222", debit_account="26", codes_locked_by_user=True,
    )
    purchase = SimpleNamespace(
        id=101, purchase_method="advance", status="work_in_progress",
        reimbursement_user_id=1, items=[it_paper, it_fuel, it_locked],
    )

    class _FakeDb:
        def __init__(self):
            self.commit = AsyncMock()

        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from okpd2_codes" in sql:
                params = stmt.compile().params
                if "okpd2_codes.code =" in sql:
                    for val in params.values():
                        if isinstance(val, str) and val in okpd2_map:
                            return _FakeResult([okpd2_map[val]])
                    return _FakeResult([])
                return _FakeResult(okpd2_rows)
            return _FakeResult([])

    user = _make_user(role="admin")
    app = _build_app(_FakeDb(), lambda: user)
    client = TestClient(app)

    # 1. Без ключа LLM — deterministic fallback + уважение locked при force=False
    monkeypatch.delenv("MWS_API_KEY", raising=False)
    monkeypatch.delenv("MTS_LLM_API_KEY", raising=False)
    monkeypatch.delenv("MTS_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    resp_fb = client.post("/api/purchases/101/auto-fill-accounting-codes", json={"force": False})
    assert resp_fb.status_code == 200
    body_fb = resp_fb.json()
    assert body_fb["provider"] == "fallback"
    assert body_fb["updated_count"] == 2
    assert body_fb["skipped_locked"] == 1

    by_id_fb = {row["id"]: row for row in body_fb["items"]}
    assert by_id_fb[11]["kosgu_code"] == "346"
    assert by_id_fb[11]["debit_account"] == "10.06"
    assert by_id_fb[11]["okpd2_code"] == "17.12.14.119"

    assert by_id_fb[12]["kosgu_code"] == "343"
    assert by_id_fb[12]["debit_account"] == "10.03"
    assert by_id_fb[12]["okpd2_code"] == "19.20.21.110"

    assert by_id_fb[13]["kosgu_code"] == "222"
    assert by_id_fb[13]["codes_locked_by_user"] is True

    # 2. Мок LLM МТС через httpx.AsyncClient.post + валидация несуществующего ОКПД2 и force=True
    ac_service.clear_accounting_codes_cache()
    monkeypatch.setenv("MWS_API_KEY", "test-mts-key")

    async def _fake_post(self, url, **kwargs):
        user_content = kwargs["json"]["messages"][1]["content"]
        if "Такси" in user_content:
            content_json = '{"okpd2_code": "99.99.99.999", "kosgu_code": "226", "debit_account": "44.1"}'
        elif "Бензин" in user_content:
            content_json = '{"okpd2_code": "19.20.21.110", "kosgu_code": "343", "debit_account": "10.3"}'
        else:
            content_json = '{"okpd2_code": "17.12.14.119", "kosgu_code": "346", "debit_account": "10.6"}'
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content_json}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)

    resp_llm = client.post("/api/purchases/101/auto-fill-accounting-codes", json={"force": True})
    assert resp_llm.status_code == 200
    body_llm = resp_llm.json()
    assert body_llm["provider"] == "mts_llm"
    assert body_llm["updated_count"] == 3
    assert body_llm["skipped_locked"] == 0

    by_id_llm = {row["id"]: row for row in body_llm["items"]}
    assert by_id_llm[13]["okpd2_code"] in okpd2_map
    assert by_id_llm[13]["okpd2_code"] != "99.99.99.999"
    assert by_id_llm[13]["kosgu_code"] == "226"
    assert by_id_llm[13]["debit_account"] == "44.01"
    assert by_id_llm[13]["codes_locked_by_user"] is False


def test_patch_accounting_codes_by_accountant_on_approved_advance():
    """Бухгалтер может править коды на утверждённом (approved/paid) отчёте, обычный employee — 403."""
    purchase = SimpleNamespace(
        id=202, purchase_method="advance", status="paid", approval_status="approved",
        reimbursement_user_id=2, assigned_user_id=2,
    )
    item = SimpleNamespace(
        id=303, purchase_id=202, item_name="Картридж",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )

    class _FakeDb:
        def __init__(self):
            self.commit = AsyncMock()

        async def get(self, model, ident):
            if model is Purchase and ident == 202:
                return purchase
            if model is PurchaseItem and ident == 303:
                return item
            return None

        async def execute(self, stmt):
            return _FakeResult([])

    active_user = _make_user(user_id=2, role="employee", position="Специалист")
    app = _build_app(_FakeDb(), lambda: active_user)
    client = TestClient(app)

    # Обычный сотрудник на approved/paid получает 403
    resp_emp = client.patch(
        "/api/purchases/202/items/303/accounting-codes",
        json={"kosgu_code": "346", "debit_account": "10.06"},
    )
    assert resp_emp.status_code == 403

    # Переключаемся на бухгалтера (role='employee', position='Бухгалтер') — разрешено в любом статусе
    active_user = _make_user(user_id=3, role="employee", position="Бухгалтер")
    resp_buh = client.patch(
        "/api/purchases/202/items/303/accounting-codes",
        json={"okpd2_code": " 28.23.25.000 ", "kosgu_code": "346", "debit_account": "10.9"},
    )
    assert resp_buh.status_code == 200
    res_data = resp_buh.json()
    assert res_data["id"] == 303
    assert res_data["okpd2_code"] == "28.23.25.000"
    assert res_data["kosgu_code"] == "346"
    assert res_data["debit_account"] == "10.09"
    assert res_data["codes_locked_by_user"] is True


def test_ao1_xlsx_two_sheets_split_receipts_and_totals_match(monkeypatch):
    """Выгрузка АО-1 (.xlsx): 2 листа, разбивка чека по разным debit_account, Итого == resolve_advance_items_total."""
    ctr_shop = SimpleNamespace(id=50, name="ООО «Комус»", full_name="Общество с ограниченной ответственностью «Комус»", inn="7709876543")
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

    # 1. Прямая проверка генератора build_advance_report_ao1_xlsx
    buf = build_advance_report_ao1_xlsx(
        purchase,
        receipts=[r1],
        org_name="ООО «ВСКС-Тест»",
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
    joined = "\n".join(str(cell.value) for row in ws1.iter_rows() for cell in row if cell.value is not None)
    assert "0302001" in joined
    assert "12345678" in joined
    assert "АВАНСОВЫЙ ОТЧЕТ" in joined
    assert "Расписка" in joined
    assert "Оборотная сторона формы № АО-1" in joined
    assert "10042" in joined
    assert "Без чека" in joined

    buh_total_row = next(row for row in ws1.iter_rows(values_only=True) if row[5] == "Итого по бухгалтерской записи")
    assert float(buh_total_row[7]) == pytest.approx(expected_total)

    rev_rows = [row for row in ws1.iter_rows(values_only=True) if isinstance(row[0], int) and row[8] in ("10.06", "10.09", "26")]
    assert len(rev_rows) == 3
    assert {row[8]: float(row[4]) for row in rev_rows} == {"10.06": 1000.0, "10.09": 2200.0, "26": 650.5}

    rev_total_row = next(row for row in ws1.iter_rows(values_only=True) if row[0] == "Итого")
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

    # 2. HTTP-проверка GET /api/purchases/{id}/advance-report-ao1.xlsx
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


def test_owner_cases_no_garbage_codes_and_service_inference(monkeypatch):
    """Кейсы владельца (CL-52 фикс):
    1) Восстановитель щеток стеклоочистителя -> Товар, НЕ 01.11, КОСГУ 346, счёт 10.05/10.09;
    2) Пусковое устройство + Пусковое зарядное устройство (ООО «ИНТЕРНЕТ РЕШЕНИЯ») -> единая товарная категория, НЕ 01.11, НЕ 221;
    3) Доставка -> service/услуга, КОСГУ 222, НЕ 02.40 бревна.
    """
    ac_service.clear_accounting_codes_cache()
    monkeypatch.delenv("MWS_API_KEY", raising=False)
    monkeypatch.delenv("MTS_LLM_API_KEY", raising=False)
    monkeypatch.delenv("MTS_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    wipers_name = (
        "Восстановитель щеток стеклоочистителя автомобиля, инструмент для ремонта "
        "и восстановления резинок дворников, точилка для щеток стеклоочистителя"
    )
    starter_name = "Пусковое устройство для автомобиля Green Keeper 12В"
    charger_name = "Пусковое зарядное устройство с компрессором для автомобиля"

    assert infer_item_type_from_name(wipers_name, None) == "goods"
    assert infer_item_type_from_name(starter_name, None) == "goods"
    assert infer_item_type_from_name("Доставка", "товар") == "service"
    assert infer_item_type_from_name("Курьерская доставка", "goods") == "service"

    okpd2_rows = [
        Okpd2Code(code="01.11.81.110", name="Бобы соевые для посева", section="A"),
        Okpd2Code(code="02.40.10.124", name="Услуги по транспортированию бревен внутри лесосеки", section="A"),
        Okpd2Code(code="29.31.23.120", name="Стеклоочистители, антиобледенители и антизапотеватели для транспортных средств и мотоциклов", section="C"),
        Okpd2Code(code="29.31.22.110", name="Оборудование электрическое для пуска двигателей внутреннего сгорания", section="C"),
        Okpd2Code(code="53.20.11.190", name="Услуги по курьерской доставке различными видами транспорта прочие", section="H"),
    ]
    okpd2_map = {r.code: r for r in okpd2_rows}

    it_wipers = SimpleNamespace(
        id=1, purchase_id=777, item_name=wipers_name, item_type=None,
        contractor_name="ООО «ИНТЕРНЕТ РЕШЕНИЯ»",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    it_starter = SimpleNamespace(
        id=2, purchase_id=777, item_name=starter_name, item_type="товар",
        contractor_name="ООО «ИНТЕРНЕТ РЕШЕНИЯ»",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    it_charger = SimpleNamespace(
        id=3, purchase_id=777, item_name=charger_name, item_type="товар",
        contractor_name="ООО «ИНТЕРНЕТ РЕШЕНИЯ»",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    it_delivery = SimpleNamespace(
        id=4, purchase_id=777, item_name="Доставка", item_type="товар",
        contractor_name="ООО «ИНТЕРНЕТ РЕШЕНИЯ»",
        okpd2_code=None, kosgu_code=None, debit_account=None, codes_locked_by_user=False,
    )
    purchase = SimpleNamespace(
        id=777, purchase_method="advance", status="work_in_progress",
        reimbursement_user_id=1,
        items=[it_wipers, it_starter, it_charger, it_delivery],
    )

    class _FakeDb:
        def __init__(self):
            self.commit = AsyncMock()

        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from okpd2_codes" in sql:
                params = stmt.compile().params
                if "okpd2_codes.code =" in sql:
                    for val in params.values():
                        if isinstance(val, str) and val in okpd2_map:
                            return _FakeResult([okpd2_map[val]])
                    return _FakeResult([])
                # Имитируем фильтрацию ~code.like('01.%') и т.п. в SQLite/Postgres
                rows = list(okpd2_rows)
                if "not like" in sql:
                    rows = [r for r in rows if not r.code.startswith(("01.", "02.", "03."))]
                return _FakeResult(rows)
            return _FakeResult([])

    user = _make_user(role="admin")
    app = _build_app(_FakeDb(), lambda: user)
    resp = TestClient(app).post("/api/purchases/777/auto-fill-accounting-codes", json={"force": False})
    assert resp.status_code == 200
    by_id = {row["id"]: row for row in resp.json()["items"]}

    # 1. Восстановитель щеток — Товар, НЕ 01.11, КОСГУ 346, счёт 10.05/10.09
    assert by_id[1]["okpd2_code"] != "01.11.81.110"
    assert by_id[1]["okpd2_code"] == "29.31.23.120"
    assert by_id[1]["kosgu_code"] == "346"
    assert by_id[1]["debit_account"] in ("10.05", "10.09")

    # 2. Оба пусковых устройства — одинаковая товарная категория, НЕ 01.11, НЕ 221
    assert by_id[2]["okpd2_code"] == "29.31.22.110"
    assert by_id[3]["okpd2_code"] == "29.31.22.110"
    assert by_id[2]["kosgu_code"] == by_id[3]["kosgu_code"] == "346"
    assert by_id[2]["kosgu_code"] != "221"
    assert by_id[2]["debit_account"] == by_id[3]["debit_account"] in ("10.05", "10.09")

    # 3. Доставка — стала услугой, КОСГУ 222, НЕ 02.40 бревна
    assert by_id[4]["item_type"] == "услуга"
    assert it_delivery.item_type == "услуга"
    assert by_id[4]["kosgu_code"] == "222"
    assert by_id[4]["okpd2_code"] == "53.20.11.190"
    assert not str(by_id[4]["okpd2_code"]).startswith("02.40")

    # 4. Даже если LLM ошибётся и вернёт 221 для товара или 01.11.81.110 — жёсткая консистентность отсечёт мусор
    ac_service.clear_accounting_codes_cache()
    monkeypatch.setenv("MWS_API_KEY", "fake-key")

    async def _bad_llm(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"okpd2_code": "01.11.81.110", "kosgu_code": "221", "debit_account": "10.09"}'}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _bad_llm)
    resp_guarded = TestClient(app).post("/api/purchases/777/auto-fill-accounting-codes", json={"force": True})
    assert resp_guarded.status_code == 200
    by_id_g = {row["id"]: row for row in resp_guarded.json()["items"]}
    assert by_id_g[2]["kosgu_code"] == "346"
    assert by_id_g[2]["okpd2_code"] != "01.11.81.110"

    # 5. Если в таблице только с/х мусор (01.11 / 02.40) и нет подходящего кода -> okpd2_code=None
    ac_service.clear_accounting_codes_cache()
    monkeypatch.delenv("MWS_API_KEY", raising=False)
    garbage_only = [
        Okpd2Code(code="01.11.81.110", name="Бобы соевые для посева", section="A"),
        Okpd2Code(code="02.40.10.124", name="Услуги по транспортированию бревен", section="A"),
    ]

    class _GarbageOnlyDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "okpd2_codes.code =" in sql:
                return _FakeResult([])
            if "not like" in sql:
                return _FakeResult([])
            return _FakeResult(garbage_only)

    codes_none, _ = asyncio.run(
        ac_service.resolve_accounting_codes_for_item(_GarbageOnlyDb(), "Специфический прибор XYZ", "товар")
    )
    assert codes_none["okpd2_code"] is None
    assert codes_none["kosgu_code"] == "346"


def test_okpd2_sections_and_dynamic_search():
    """GET /api/okpd2 при q='' отдаёт классы/разделы с group, при q='пусковое' ищет динамически."""
    all_rows = [
        Okpd2Code(code="01", name="Продукция и услуги сельского хозяйства и охоты", section="A"),
        Okpd2Code(code="29", name="Средства автотранспортные, прицепы и полуприцепы", section="C"),
        Okpd2Code(code="53", name="Услуги почтовой связи и услуги курьерские", section="H"),
        Okpd2Code(code="01.11.81.110", name="Бобы соевые для посева", section="A"),
        Okpd2Code(code="29.31.22.110", name="Оборудование электрическое для пуска двигателей внутреннего сгорания", section="C"),
        Okpd2Code(code="29.31.20.000", name="Устройства пусковые и генераторы для автотранспортных средств", section="C"),
    ]

    class _Okpd2FakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "length(okpd2_codes.code) = 2" in sql or "char_length(okpd2_codes.code) = 2" in sql:
                return _FakeResult([r for r in all_rows if len(r.code) == 2])
            if "not like" in sql:
                return _FakeResult([r for r in all_rows if not r.code.startswith(("01.", "02.", "03."))])
            return _FakeResult(all_rows)

    user = _make_user(role="employee")
    app = FastAPI()
    app.include_router(okpd2_router.router)
    app.dependency_overrides[get_db] = lambda: _Okpd2FakeDb()
    app.dependency_overrides[get_current_user] = lambda: user
    client = TestClient(app)

    resp_empty = client.get("/api/okpd2?q=")
    assert resp_empty.status_code == 200
    sections = resp_empty.json()
    assert len(sections) == 3
    assert {r["code"] for r in sections} == {"01", "29", "53"}
    by_code = {r["code"]: r for r in sections}
    assert by_code["29"]["group"].startswith("Раздел C")
    assert by_code["53"]["group"].startswith("Раздел H")

    resp_search = client.get("/api/okpd2?q=пусковое")
    assert resp_search.status_code == 200
    hits = resp_search.json()
    assert len(hits) >= 1
    assert hits[0]["code"] == "29.31.20.000"
    assert hits[0]["group"].startswith("Раздел C")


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
        seller_name="ООО «ИНТЕРНЕТ РЕШЕНИЯ»", seller_inn="7704217370",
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
    cd = resp.headers.get("content-disposition", "")
    assert 'filename="AO-1_600_' in cd
    assert "filename*=UTF-8''" in cd
    wb = openpyxl.load_workbook(BytesIO(resp.content), data_only=True)
    assert wb.sheetnames == ["АО-1", "Позиции (для 1С)"]
    ws2_rows = list(wb["Позиции (для 1С)"].iter_rows(values_only=True))
    assert ws2_rows[1][1] == "#910"
    assert ws2_rows[2][6] == "Услуга"
    assert float(ws2_rows[3][10]) == pytest.approx(2000.0)
