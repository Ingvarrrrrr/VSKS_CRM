"""Тесты усиленной проверки соответствия статей расходов между выпиской
(BankPayment) и планом закупок (Purchase / FeoCategory), а также отдачи
флага `statement_article_mismatch` для реестра и карточки закупок.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.models.bank_statement import BankPayment
from app.models.contractor import Contractor
from app.models.expense_code import ExpenseCode
from app.models.feo_category import FeoCategory
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.subsidy import Subsidy
from app.services.article_mismatch_check import build_purchase_statement_mismatches
from app.services.purchase_serializers import _purchase_to_full
from app.services.subsidy_control_code_check import (
    check_statement_code_and_kind,
    resolve_purchase_feo_name,
)
from app.services.subsidy_control_sheet import build_control_sheet
from app.services.subsidy_payment_control import build_payment_control


class _FakeScalars:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return _FakeScalars(self._rows)

    def all(self):
        return list(self._rows)


class _FakeAsyncSession:
    def __init__(
        self,
        *,
        expense_codes=None,
        control_codes=None,
        feo_categories=None,
        bank_payments=None,
        purchases=None,
        payments=None,
        purchase_items=None,
        contractors=None,
    ):
        self.expense_codes = list(expense_codes or [])
        self.control_codes = list(control_codes or [])
        self.feo_categories = list(feo_categories or [])
        self.bank_payments = list(bank_payments or [])
        self.purchases = list(purchases or [])
        self.payments = list(payments or [])
        self.purchase_items = list(purchase_items or [])
        self.contractors = list(contractors or [])

    async def execute(self, stmt):
        sql = str(stmt)
        if "FROM subsidy_payment_control_codes" in sql:
            return _FakeResult([c.code for c in self.control_codes])
        if "FROM expense_codes" in sql:
            if "WHERE expense_codes.is_procurement" in sql:
                return _FakeResult([c.code for c in self.expense_codes if c.is_procurement])
            return _FakeResult(self.expense_codes)
        if "FROM feo_categories" in sql:
            return _FakeResult(self.feo_categories)
        if "FROM bank_payments" in sql:
            return _FakeResult(self.bank_payments)
        if "FROM payments" in sql:
            if "JOIN purchases" in sql and "purchases.subsidy_id !=" in sql:
                return _FakeResult([])
            if "payments.confirmed_by_statement IS true" in sql and "payments.bank_payment_id IS NOT NULL" in sql:
                return _FakeResult([
                    pay for pay in self.payments
                    if pay.confirmed_by_statement and pay.bank_payment_id is not None
                ])
            if "payments.confirmed_by_statement IS false" in sql:
                return _FakeResult([
                    pay for pay in self.payments
                    if pay.payment_source == "manual" and not pay.confirmed_by_statement
                ])
            return _FakeResult(self.payments)
        if "FROM contract_items" in sql:
            return _FakeResult([])
        if "FROM purchase_items" in sql:
            if "sum(" in sql.lower():
                return _FakeResult([])
            return _FakeResult(self.purchase_items)
        if "FROM purchases" in sql:
            if "created_from_bank_payment_id IS NOT NULL" in sql:
                return _FakeResult([p.id for p in self.purchases if getattr(p, "created_from_bank_payment_id", None)])
            return _FakeResult([p for p in self.purchases if not getattr(p, "stopped_at", None)])
        if "FROM contractors" in sql:
            return _FakeResult(self.contractors)
        return _FakeResult([])


def test_resolve_purchase_feo_name_and_plan_code_missing_priority():
    feo_1 = FeoCategory(id=1, subsidy_id=1, parent_id=None, level=1, name="Транспортные услуги", code=None)
    feo_2 = FeoCategory(id=2, subsidy_id=1, parent_id=1, level=2, name="Оборудование", code="0300011")
    feo_map = {1: feo_1, 2: feo_2}

    p_no_code = Purchase(id=10, subsidy_id=1, item_type="услуга", treasury_code=None, feo_category_id=1)
    assert resolve_purchase_feo_name(p_no_code, feo_map) == "Транспортные услуги"
    assert resolve_purchase_feo_name(None, feo_map) is None

    bp = SimpleNamespace(expense_code="0200032", raw_json={"КОД РАСХОДОВ": "200"}, purpose_text="")
    res_missing = check_statement_code_and_kind(bp, [p_no_code], feo_map=feo_map)
    assert res_missing["code_check_status"] == "plan_code_missing"
    assert res_missing["plan_feo_name"] == "Транспортные услуги"
    assert "В плане не указан казначейский код статьи (выписка: 200)" == res_missing["code_check_message"]

    # Priority: kind_mismatch > code_mismatch > plan_code_missing > ok
    p_kind_mismatch_no_code = Purchase(
        id=11, subsidy_id=1, item_type="товар", treasury_code=None, feo_category_id=1,
    )
    res_kind = check_statement_code_and_kind(bp, [p_kind_mismatch_no_code], feo_map=feo_map)
    assert res_kind["code_check_status"] == "kind_mismatch"
    assert res_kind["plan_feo_name"] == "Транспортные услуги"

    # FeoCategory.code fallback -> code_mismatch
    p_with_feo_code = Purchase(id=12, subsidy_id=1, item_type="товар", treasury_code=None, feo_category_id=2)
    res_code = check_statement_code_and_kind(
        SimpleNamespace(expense_code="0300099", raw_json={"КОД РАСХОДОВ": "300"}, purpose_text=""),
        [p_with_feo_code],
        feo_map=feo_map,
    )
    assert res_code["code_check_status"] == "code_mismatch"
    assert res_code["plan_code"] == "0300011"
    assert res_code["plan_feo_name"] == "Оборудование"


@pytest.mark.asyncio
async def test_build_control_sheet_includes_feo_name_and_plan_code_missing():
    subsidy = Subsidy(id=7, name="ФАДМ 2026", year=2026, agreement_number="АГР-7")
    ec_200 = ExpenseCode(code="0200032", name="Услуги связи", kind="услуга", is_procurement=True, is_active=True)
    feo_no_code = FeoCategory(id=50, subsidy_id=7, parent_id=None, level=1, name="Связь и интернет", code=None)
    ctr = Contractor(id=1, name="ООО Альфа", inn="7701000001")

    bp = BankPayment(
        id=101, payment_number="1", payment_date=datetime.date(2026, 3, 1),
        status="ИСПОЛНЕН", amount=Decimal("1000.00"),
        payee_name="ООО Альфа", payee_inn="7701000001",
        expense_code="0200032", raw_json={"Код расходов": "200"},
        purpose_text="Оплата связи", subsidy_id=7,
    )
    p = Purchase(
        id=201, subsidy_id=7, contractor_id=1, feo_category_id=50,
        registry_number="Р-1", item_type="услуга", treasury_code=None,
        subject="Интернет", contract_price=Decimal("1000.00"),
    )
    pay = Payment(
        id=301, purchase_id=201, bank_payment_id=101, document_number="1",
        payment_date=datetime.date(2026, 3, 1), amount=Decimal("1000.00"),
        confirmed_by_statement=True, payment_source="statement",
    )

    db = _FakeAsyncSession(
        expense_codes=[ec_200],
        feo_categories=[feo_no_code],
        bank_payments=[bp],
        purchases=[p],
        payments=[pay],
        contractors=[ctr],
    )
    cs = await build_control_sheet(db, subsidy)
    assert cs["summary"]["plan_code_missing_count"] == 1
    row = cs["rows"][0]
    assert row["status"] == "matched_warn"
    assert row["code_check_status"] == "plan_code_missing"
    assert row["plan"]["feo_name"] == "Связь и интернет"
    assert any("В плане не указан казначейский код статьи" in msg for msg in row["issues"])


@pytest.mark.asyncio
async def test_build_payment_control_article_mismatches_and_suspect():
    sub = Subsidy(id=10, name="ФАДМ 2026", year=2026, agreement_number="АГР-10")
    ec_200_32 = ExpenseCode(code="0200032", name="Услуги связи", kind="услуга", is_procurement=True, is_active=True)
    ec_200_12 = ExpenseCode(code="0200012", name="Аренда", kind="услуга", is_procurement=True, is_active=True)
    ec_non_proc = ExpenseCode(code="0810004", name="Прочие выплаты", kind="прочее", is_procurement=False, is_active=True)

    feo_root = FeoCategory(id=1, subsidy_id=10, parent_id=None, level=1, name="Расходы ФАДМ", code="0200032")
    feo_no_code = FeoCategory(id=2, subsidy_id=10, parent_id=None, level=1, name="Без кода ФЭО", code=None)

    ctr_a = Contractor(id=1, name="ООО Альфа", inn="7701112233")
    ctr_b = Contractor(id=2, name="ООО «Бета Плюс»", inn="7709998877")

    p_kind = Purchase(
        id=101, subsidy_id=10, contractor_id=1, feo_category_id=1,
        item_type="товар", treasury_code="0200032",
        subject="Сервер", contract_price=Decimal("10000.00"), status="paid",
    )
    p_code = Purchase(
        id=102, subsidy_id=10, contractor_id=1, feo_category_id=1,
        item_type="услуга", treasury_code=None,
        subject="Связь", contract_price=Decimal("5000.00"), status="paid",
    )
    p_missing = Purchase(
        id=103, subsidy_id=10, contractor_id=1, feo_category_id=2,
        item_type="услуга", treasury_code=None,
        subject="Канцелярия", contract_price=Decimal("2000.00"), status="paid",
    )
    p_unpaid = Purchase(
        id=104, subsidy_id=10, contractor_id=2, feo_category_id=1,
        registry_number="З-404", item_type="услуга",
        subject="Поездные билеты", contract_price=Decimal("3500.00"), status="contracted",
    )

    bp_kind = BankPayment(
        id=1001, payment_number="101", payment_date=datetime.date(2026, 5, 1),
        status="ИСПОЛНЕН", amount=Decimal("10000.00"),
        payee_inn=ctr_a.inn, payee_name=ctr_a.name,
        expense_code="0200032", raw_json={"КОД РАСХОДОВ": "200"}, subsidy_id=10,
    )
    bp_code = BankPayment(
        id=1002, payment_number="102", payment_date=datetime.date(2026, 5, 2),
        status="ИСПОЛНЕН", amount=Decimal("5000.00"),
        payee_inn=ctr_a.inn, payee_name=ctr_a.name,
        expense_code="0200012", raw_json={"КОД РАСХОДОВ": "200"}, subsidy_id=10,
    )
    bp_missing = BankPayment(
        id=1003, payment_number="103", payment_date=datetime.date(2026, 5, 3),
        status="ИСПОЛНЕН", amount=Decimal("2000.00"),
        payee_inn=ctr_a.inn, payee_name=ctr_a.name,
        expense_code="0200032", raw_json={"КОД РАСХОДОВ": "200"}, subsidy_id=10,
    )
    # 0810004 is not_reconciled; payee_inn is None -> matches ctr_b by name substring + amount
    bp_suspect = BankPayment(
        id=1004, payment_number="104", payment_date=datetime.date(2026, 5, 4),
        status="ИСПОЛНЕН", amount=Decimal("3500.01"),
        payee_inn=None, payee_name="Бета Плюс",
        expense_code="0810004", raw_json={"КОД РАСХОДОВ": "810"}, subsidy_id=10,
    )
    # Unrelated not_reconciled row
    bp_clean_non_rec = BankPayment(
        id=1005, payment_number="105", payment_date=datetime.date(2026, 5, 5),
        status="ИСПОЛНЕН", amount=Decimal("900.00"),
        payee_inn="7700000000", payee_name="ФНС России",
        expense_code="0810004", raw_json={"КОД РАСХОДОВ": "810"}, subsidy_id=10,
    )

    pays = [
        Payment(id=1, purchase_id=101, bank_payment_id=1001, amount=Decimal("10000.00"), confirmed_by_statement=True, payment_source="statement"),
        Payment(id=2, purchase_id=102, bank_payment_id=1002, amount=Decimal("5000.00"), confirmed_by_statement=True, payment_source="statement"),
        Payment(id=3, purchase_id=103, bank_payment_id=1003, amount=Decimal("2000.00"), confirmed_by_statement=True, payment_source="statement"),
    ]

    db = _FakeAsyncSession(
        expense_codes=[ec_200_32, ec_200_12, ec_non_proc],
        feo_categories=[feo_root, feo_no_code],
        bank_payments=[bp_kind, bp_code, bp_missing, bp_suspect, bp_clean_non_rec],
        purchases=[p_kind, p_code, p_missing, p_unpaid],
        payments=pays,
        contractors=[ctr_a, ctr_b],
    )

    res = await build_payment_control(db, sub)
    by_num = {r["payment_number"]: r for r in res["rows"]}

    assert by_num["101"]["code_check_status"] == "kind_mismatch"
    assert by_num["101"]["plan_code"] == "0200032"
    assert by_num["101"]["plan_feo_name"] == "Расходы ФАДМ"

    assert by_num["102"]["code_check_status"] == "code_mismatch"
    assert by_num["102"]["plan_code"] == "0200032"
    assert by_num["102"]["plan_feo_name"] == "Расходы ФАДМ"

    assert by_num["103"]["code_check_status"] == "plan_code_missing"
    assert by_num["103"]["plan_feo_name"] == "Без кода ФЭО"

    assert by_num["104"]["status"] == "not_reconciled"
    assert by_num["104"]["code_check_status"] == "suspect_non_reconciled"
    assert "#З-404" in by_num["104"]["code_check_message"]
    assert by_num["104"]["suspect_purchase"]["id"] == 104
    assert by_num["104"]["suspect_purchase"]["plan_code"] == "0200032"
    assert by_num["104"]["suspect_purchase"]["plan_feo_name"] == "Расходы ФАДМ"

    assert by_num["105"]["code_check_status"] is None
    assert by_num["105"]["suspect_purchase"] is None

    am = res["article_mismatches"]
    assert am["mismatch_count"] == 2
    assert abs(am["mismatch_total"] - 15000.0) < 0.01
    assert am["plan_code_missing_count"] == 1
    assert abs(am["plan_code_missing_total"] - 2000.0) < 0.01
    assert am["suspect_not_reconciled_count"] == 1
    assert abs(am["suspect_not_reconciled_total"] - 3500.01) < 0.01

    assert [f["total"] for f in am["flows"]] == [10000.0, 5000.0, 3500.01]
    assert am["flows"][0]["status"] == "kind_mismatch"
    assert am["flows"][1]["status"] == "code_mismatch"
    assert am["flows"][2]["status"] == "suspect_non_reconciled"
    assert am["flows"][2]["plan_code"] == "0200032"

    art_by_code = {a["code"]: a for a in res["articles"]}
    assert art_by_code["0200032"]["mismatch_count"] == 1
    assert abs(art_by_code["0200032"]["mismatch_total"] - 10000.0) < 0.01
    assert art_by_code["0200012"]["mismatch_count"] == 1
    assert abs(art_by_code["0200012"]["mismatch_total"] - 5000.0) < 0.01
    assert art_by_code["0810004"]["mismatch_count"] == 0
    assert art_by_code["0810004"]["mismatch_total"] == 0.0


@pytest.mark.asyncio
async def test_build_purchase_statement_mismatches_and_serializer():
    ec_12 = ExpenseCode(code="0200012", name="Аренда помещений", kind="услуга", is_procurement=True, is_active=True)
    ec_32 = ExpenseCode(code="0200032", name="Услуги связи", kind="услуга", is_procurement=True, is_active=True)
    ec_300 = ExpenseCode(code="0300011", name="Закупка оборудования", kind="товар", is_procurement=True, is_active=True)
    feo = FeoCategory(id=1, subsidy_id=10, parent_id=None, level=1, name="Аренда помещений", code="0200012")
    feo_empty = FeoCategory(id=2, subsidy_id=10, parent_id=None, level=1, name="Пустой код", code=None)

    p_multi = Purchase(
        id=501, subsidy_id=10, feo_category_id=1,
        item_type="услуга", subject="Аренда оборудования",
        contract_price=Decimal("2000.00"), status="paid",
        tz_vat_on_top=False, contract_vat_on_top=False, feo_per_item=False, tz_not_required=False,
        items=[], files=[],
    )
    p_no_code = Purchase(
        id=502, subsidy_id=10, feo_category_id=2,
        item_type="услуга", subject="Услуга без кода",
        contract_price=Decimal("1000.00"), status="paid",
        tz_vat_on_top=False, contract_vat_on_top=False, feo_per_item=False, tz_not_required=False,
        items=[], files=[],
    )
    p_ok = Purchase(
        id=503, subsidy_id=10, feo_category_id=1,
        item_type="услуга", subject="Аренда офиса",
        contract_price=Decimal("1000.00"), status="paid",
        tz_vat_on_top=False, contract_vat_on_top=False, feo_per_item=False, tz_not_required=False,
        items=[], files=[],
    )

    # 201 -> code_mismatch (both услуга, but 0200032 != 0200012)
    bp_code = BankPayment(
        id=201, payment_number="201", payment_date=datetime.date(2026, 4, 1),
        amount=Decimal("1000.00"), expense_code="0200032", raw_json={"КОД РАСХОДОВ": "200"},
    )
    # 202 -> kind_mismatch (300 Товар vs Услуга in plan)
    bp_kind = BankPayment(
        id=202, payment_number="202", payment_date=datetime.date(2026, 4, 2),
        amount=Decimal("1000.00"), expense_code="0300011", raw_json={"КОД РАСХОДОВ": "300"},
    )
    bp_no_code = BankPayment(
        id=203, payment_number="203", payment_date=datetime.date(2026, 4, 3),
        amount=Decimal("1000.00"), expense_code="0200012", raw_json={"КОД РАСХОДОВ": "200"},
    )
    bp_ok = BankPayment(
        id=204, payment_number="204", payment_date=datetime.date(2026, 4, 4),
        amount=Decimal("1000.00"), expense_code="0200012", raw_json={"КОД РАСХОДОВ": "200"},
    )

    pays = [
        Payment(id=1, purchase_id=501, bank_payment_id=201, amount=Decimal("1000.00"), confirmed_by_statement=True),
        Payment(id=2, purchase_id=501, bank_payment_id=202, amount=Decimal("1000.00"), confirmed_by_statement=True),
        Payment(id=3, purchase_id=502, bank_payment_id=203, amount=Decimal("1000.00"), confirmed_by_statement=True),
        Payment(id=4, purchase_id=503, bank_payment_id=204, amount=Decimal("1000.00"), confirmed_by_statement=True),
        # Unconfirmed payment on p_ok should be ignored
        Payment(id=5, purchase_id=503, bank_payment_id=201, amount=Decimal("1000.00"), confirmed_by_statement=False),
    ]

    db = _FakeAsyncSession(
        expense_codes=[ec_12, ec_32, ec_300],
        feo_categories=[feo, feo_empty],
        bank_payments=[bp_code, bp_kind, bp_no_code, bp_ok],
        purchases=[p_multi, p_no_code, p_ok],
        payments=pays,
    )

    mismatches = await build_purchase_statement_mismatches(db, [p_multi, p_no_code, p_ok])
    assert p_no_code.id not in mismatches
    assert p_ok.id not in mismatches
    assert p_multi.id in mismatches
    mm = mismatches[501]
    assert mm["status"] == "kind_mismatch"
    assert mm["mismatch_count"] == 2
    assert mm["statement_code"] == "0300011"
    assert mm["statement_code_short"] == "300"
    assert mm["statement_expense_name"] == "Закупка оборудования"
    assert mm["plan_code"] == "0200012"
    assert mm["plan_feo_name"] == "Аренда помещений"
    assert mm["payment_number"] == "202"
    assert mm["payment_date"] == "2026-04-02"

    # Verify PurchaseOutFull serializer attaches statement_article_mismatch
    out_multi = _purchase_to_full(
        p_multi, contractors={}, subsidies={10: "ФАДМ"},
        statement_article_mismatch_map=mismatches,
    )
    assert out_multi.statement_article_mismatch == mm

    out_ok = _purchase_to_full(
        p_ok, contractors={}, subsidies={10: "ФАДМ"},
        statement_article_mismatch_map=mismatches,
    )
    assert out_ok.statement_article_mismatch is None
