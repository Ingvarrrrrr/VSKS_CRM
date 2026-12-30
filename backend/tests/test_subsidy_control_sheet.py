"""Unit and service tests for subsidy_control_sheet, natural payment sorting,
200=Услуга / 300=Товар code verification, statement sheet, and xlsx export.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

from app.models.bank_statement import BankPayment, BankStatementImport
from app.models.contractor import Contractor
from app.models.expense_code import ExpenseCode
from app.models.feo_category import FeoCategory
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy
from app.models.subsidy_payment_control_code import SubsidyPaymentControlCode
from app.services.payment_control_export import build_payment_control_xlsx
from app.services.subsidy_control_sheet import (
    build_control_sheet,
    check_statement_code_and_kind,
    expected_kind_from_expense_code,
    extract_bp_expense_codes,
    normalize_payment_number,
    payment_number_sort_key,
    resolve_purchase_kind,
    resolve_purchase_plan_code,
)
from app.services.subsidy_statement_sheet import build_statement_sheet


# ---------------------------------------------------------------------------
# In-memory fake AsyncSession for service-level tests without live Postgres
# ---------------------------------------------------------------------------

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
        imports=None,
    ):
        self.expense_codes = list(expense_codes or [])
        self.control_codes = list(control_codes or [])
        self.feo_categories = list(feo_categories or [])
        self.bank_payments = list(bank_payments or [])
        self.purchases = list(purchases or [])
        self.payments = list(payments or [])
        self.purchase_items = list(purchase_items or [])
        self.contractors = list(contractors or [])
        self.imports = list(imports or [])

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
        if "FROM bank_statement_imports" in sql:
            return _FakeResult([SimpleNamespace(id=i.id, file_name=i.file_name) for i in self.imports])
        if "FROM payments" in sql:
            if "JOIN purchases" in sql and "purchases.subsidy_id !=" in sql:
                other_pids = {p.id for p in self.purchases if getattr(p, "_other_subsidy", False)}
                return _FakeResult([pay.bank_payment_id for pay in self.payments if pay.purchase_id in other_pids])
            own_pids = {p.id for p in self.purchases if not getattr(p, "_other_subsidy", False)}
            return _FakeResult([pay for pay in self.payments if pay.purchase_id in own_pids])
        if "FROM purchases" in sql:
            return _FakeResult([p for p in self.purchases if not getattr(p, "_other_subsidy", False) and not getattr(p, "stopped_at", None)])
        if "FROM purchase_items" in sql:
            return _FakeResult(self.purchase_items)
        if "FROM contractors" in sql:
            return _FakeResult(self.contractors)
        return _FakeResult([])


# ---------------------------------------------------------------------------
# 1. Натуральная числовая сортировка и нормализация номеров
# ---------------------------------------------------------------------------

def test_payment_number_natural_sort():
    nums = ["10", "2", "1", "20", "3", "ПП-10", "ПП-2", None, ""]
    ordered = sorted(nums, key=payment_number_sort_key)
    assert ordered == ["1", "2", "3", "10", "20", "ПП-2", "ПП-10", None, ""]


def test_normalize_payment_number():
    assert normalize_payment_number(" № 0015 ") == "15"
    assert normalize_payment_number("15") == "15"
    assert normalize_payment_number("ПП-07") == "ПП07"
    assert normalize_payment_number("—") == ""


# ---------------------------------------------------------------------------
# 2. Код расходов (200=Услуга / 300=Товар) и проверка с планом
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "short_code,full_code,expected",
    [
        ("200", "0200032", "services"),
        ("0200", None, "services"),
        ("221", None, "services"),
        ("226", "0200010", "services"),
        ("300", "0300011", "goods"),
        ("0300", None, "goods"),
        ("310", None, "goods"),
        ("346", None, "goods"),
        ("100", "0100001", None),
        ("0810", "0810004", None),
        (None, None, None),
    ],
)
def test_expected_kind_from_expense_code(short_code, full_code, expected):
    assert expected_kind_from_expense_code(short_code, full_code) == expected


def test_extract_bp_expense_codes_prefers_raw_json_short_and_purpose_fallback():
    bp1 = SimpleNamespace(expense_code="0200032", raw_json={"Код расходов": 200}, purpose_text=None)
    assert extract_bp_expense_codes(bp1) == ("200", "0200032")

    bp2 = SimpleNamespace(expense_code=None, raw_json={}, purpose_text="(711К0232001;0300015) Оплата товара")
    assert extract_bp_expense_codes(bp2) == ("0300", "0300015")


def test_resolve_purchase_kind_and_plan_code():
    feo_root = FeoCategory(id=1, subsidy_id=1, parent_id=None, level=1, name="Расходы", code="0200032")
    feo_leaf = FeoCategory(id=2, subsidy_id=1, parent_id=1, level=2, name="Связь", code="1.2")
    feo_map = {1: feo_root, 2: feo_leaf}

    p_treasury = Purchase(id=10, subsidy_id=1, item_type="услуга", treasury_code="0200032", feo_category_id=2)
    assert resolve_purchase_kind(p_treasury) == "services"
    assert resolve_purchase_plan_code(p_treasury, feo_map) == "0200032"

    # Outline code "1.2" on leaf is skipped; parent's numeric expense code "0200032" is picked
    p_cat_fallback = Purchase(id=11, subsidy_id=1, item_type=None, treasury_code=None, feo_category_id=2)
    items = [PurchaseItem(id=100, purchase_id=11, item_name="Ноутбук", item_type="товар", total_price=Decimal("50000"))]
    assert resolve_purchase_kind(p_cat_fallback, items) == "goods"
    assert resolve_purchase_plan_code(p_cat_fallback, feo_map) == "0200032"


def test_check_statement_code_and_kind_all_statuses():
    bp_200 = SimpleNamespace(expense_code="0200032", raw_json={"КОД РАСХОДОВ": "200"}, purpose_text="")
    bp_300 = SimpleNamespace(expense_code="0300011", raw_json={"КОД РАСХОДОВ": "300"}, purpose_text="")

    # unlinked
    res_unlinked = check_statement_code_and_kind(bp_200, [])
    assert res_unlinked["code_check_status"] == "unlinked"
    assert res_unlinked["bp_expected_kind"] == "services"

    # ok (200 Услуга <-> Услуга, compatible code 200 <-> 0200032)
    p_srv_ok = Purchase(id=1, subsidy_id=1, item_type="услуга", treasury_code="0200032")
    res_ok = check_statement_code_and_kind(bp_200, [p_srv_ok])
    assert res_ok["code_check_status"] == "ok"

    # ok with broad group code 300 in plan vs 0300011 in statement
    p_goods_group = Purchase(id=2, subsidy_id=1, item_type="товар", treasury_code="300")
    res_ok_grp = check_statement_code_and_kind(bp_300, [p_goods_group])
    assert res_ok_grp["code_check_status"] == "ok"

    # kind_mismatch (200 Услуга vs Товар in plan)
    p_goods_wrong = Purchase(id=3, subsidy_id=1, item_type="товар", treasury_code="200")
    res_kind_err = check_statement_code_and_kind(bp_200, [p_goods_wrong])
    assert res_kind_err["code_check_status"] == "kind_mismatch"
    assert "200/300" in res_kind_err["code_check_message"]

    # code_mismatch (both services, but 0200032 != 0200099)
    p_srv_wrong_code = Purchase(id=4, subsidy_id=1, item_type="услуга", treasury_code="0200099")
    res_code_err = check_statement_code_and_kind(bp_200, [p_srv_wrong_code])
    assert res_code_err["code_check_status"] == "code_mismatch"
    assert "0200032" in res_code_err["code_check_message"]
    assert "0200099" in res_code_err["code_check_message"]

    # plan_code_missing (statement has code 200/0200032, purchase has no treasury_code or FeoCategory.code)
    feo_no_code = FeoCategory(id=9, subsidy_id=1, parent_id=None, level=1, name="Прочие услуги", code=None)
    p_no_code = Purchase(id=5, subsidy_id=1, item_type="услуга", treasury_code=None, feo_category_id=9)
    res_missing = check_statement_code_and_kind(bp_200, [p_no_code], feo_map={9: feo_no_code})
    assert res_missing["code_check_status"] == "plan_code_missing"
    assert res_missing["plan_feo_name"] == "Прочие услуги"
    assert "200" in res_missing["code_check_message"]


# ---------------------------------------------------------------------------
# 3. Двусторонняя сверка build_control_sheet, build_statement_sheet и Excel
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_build_control_sheet_and_statement_sheet_and_xlsx():
    subsidy = Subsidy(id=7, name="ФАДМ 2026", year=2026, agreement_number="091-10-2026-008")
    c_ok = Contractor(id=1, name="ООО Альфа", inn="7701000001")
    c_other = Contractor(id=2, name="ООО Бета", inn="7702000002")

    ec_200 = ExpenseCode(code="0200032", name="Услуги связи", kind="услуга", is_procurement=True, is_active=True)
    ec_300 = ExpenseCode(code="0300011", name="Закупка оборудования", kind="товар", is_procurement=True, is_active=True)
    ec_100 = ExpenseCode(code="0100001", name="Оплата труда", kind="персонал", is_procurement=False, is_active=True)

    # 1) №10 — matched_ok (привязано, сумма/ИНН/код/300=Товар совпадают)
    bp_10 = BankPayment(
        id=101, payment_number="10", payment_date=datetime.date(2026, 3, 10),
        status="ИСПОЛНЕН", amount=Decimal("15000.00"),
        payee_name="ООО Альфа", payee_inn="7701000001",
        expense_code="0300011", raw_json={"Код расходов": "300"},
        purpose_text="Оплата оборудования", subsidy_id=7,
    )
    p_10 = Purchase(
        id=201, subsidy_id=7, contractor_id=1, registry_number="РЕЕ-10",
        purchase_number=10, item_type="товар", treasury_code="0300011",
        subject="Ноутбуки", contract_price=Decimal("15000.00"),
    )
    pay_10 = Payment(
        id=301, purchase_id=201, bank_payment_id=101, document_number="10",
        payment_date=datetime.date(2026, 3, 10), amount=Decimal("15000.00"),
        confirmed_by_statement=True, payment_source="statement",
    )

    # 2) №2 — matched_warn (привязано, но код 200 Услуга <-> Товар в плане + расхождение суммы)
    bp_2 = BankPayment(
        id=102, payment_number="2", payment_date=datetime.date(2026, 3, 2),
        status="ИСПОЛНЕН", amount=Decimal("5000.00"),
        payee_name="ООО Альфа", payee_inn="7701000001",
        expense_code="0200032", raw_json={"Код расходов": "200"},
        purpose_text="Услуги аренды", subsidy_id=7,
    )
    p_2 = Purchase(
        id=202, subsidy_id=7, contractor_id=1, registry_number="РЕЕ-2",
        purchase_number=2, item_type="товар", treasury_code="0200032",
        subject="Аренда", contract_price=Decimal("4800.00"),
    )
    pay_2 = Payment(
        id=302, purchase_id=202, bank_payment_id=102, document_number="2",
        payment_date=datetime.date(2026, 3, 2), amount=Decimal("4800.00"),
        confirmed_by_statement=True, payment_source="statement",
    )

    # 3) №1 — missing_in_plan (есть в выписке, отсутствует в плане)
    bp_1 = BankPayment(
        id=103, payment_number="1", payment_date=datetime.date(2026, 3, 1),
        status="ИСПОЛНЕН", amount=Decimal("3200.00"),
        payee_name="ООО Бета", payee_inn="7702000002",
        expense_code="0200032", raw_json={"Код расходов": "200"},
        purpose_text="Интернет", subsidy_id=7,
    )

    # 4) №99 — зарплата (не сверяется как закупочная, в контрольный лист не попадает)
    bp_salary = BankPayment(
        id=104, payment_number="99", payment_date=datetime.date(2026, 3, 15),
        status="ИСПОЛНЕН", amount=Decimal("40000.00"),
        payee_name="Сотрудник", payee_inn="7703000003",
        expense_code="0100001", raw_json={"Код расходов": "100"},
        purpose_text="Зарплата", subsidy_id=7,
    )

    # 5) №5 — missing_in_statement (есть в плане закупок, отсутствует в выписке)
    p_5 = Purchase(
        id=205, subsidy_id=7, contractor_id=2, registry_number="РЕЕ-5",
        purchase_number=5, item_type="услуга", treasury_code="0200032",
        subject="Доставка", contract_price=Decimal("7000.00"),
        payment_doc_number="5", payment_doc_date=datetime.date(2026, 3, 5),
    )

    db = _FakeAsyncSession(
        expense_codes=[ec_200, ec_300, ec_100],
        bank_payments=[bp_10, bp_2, bp_1, bp_salary],
        purchases=[p_10, p_2, p_5],
        payments=[pay_10, pay_2],
        contractors=[c_ok, c_other],
        imports=[BankStatementImport(id=1, file_name="vypiska.xlsx")],
    )

    # Проверяем контрольный лист
    cs = await build_control_sheet(db, subsidy)
    assert [r["payment_number"] for r in cs["rows"]] == ["1", "2", "5", "10"]
    by_num = {r["payment_number"]: r for r in cs["rows"]}
    assert by_num["1"]["status"] == "missing_in_plan"
    assert by_num["2"]["status"] == "matched_warn"
    assert by_num["2"]["code_check_status"] == "kind_mismatch"
    assert by_num["5"]["status"] == "missing_in_statement"
    assert by_num["10"]["status"] == "matched_ok"
    assert by_num["10"]["code_check_status"] == "ok"

    assert cs["summary"]["statement_count"] == 3
    assert cs["summary"]["plan_count"] == 3
    assert cs["summary"]["matched_ok_count"] == 1
    assert cs["summary"]["matched_warn_count"] == 1
    assert cs["summary"]["code_mismatch_count"] == 1
    assert cs["summary"]["missing_in_plan_count"] == 1
    assert cs["summary"]["missing_in_statement_count"] == 1

    # Проверяем лист «Выписка» (сортировка 1, 2, 10, 99 + проверка 200/300)
    stmt_sheet = await build_statement_sheet(db, subsidy)
    assert [r["payment_number"] for r in stmt_sheet["rows"]] == ["1", "2", "10", "99"]
    stmt_by_num = {r["payment_number"]: r for r in stmt_sheet["rows"]}
    assert stmt_by_num["2"]["code_check_status"] == "kind_mismatch"
    assert stmt_by_num["10"]["code_check_status"] == "ok"
    assert stmt_by_num["1"]["code_check_status"] == "unlinked"

    # Проверяем экспорт в Excel
    xlsx_data = {
        "totals": {"attached_count": 2, "statement_count": 3, "unattached_count": 1, "unattached_total": 3200.0},
        "rows": [],
        "control_sheet": cs,
    }
    buf = build_payment_control_xlsx(xlsx_data, subsidy.name)
    wb = load_workbook(buf)
    assert "Контрольный лист" in wb.sheetnames
    assert "Платёжки" in wb.sheetnames
    assert "Не привязаны" in wb.sheetnames
    assert "Отмечено, не подтверждено" in wb.sheetnames
    ws = wb["Контрольный лист"]
    exported_nums = [ws.cell(row=r, column=1).value for r in range(5, 9)]
    assert exported_nums == ["1", "2", "5", "10"]
