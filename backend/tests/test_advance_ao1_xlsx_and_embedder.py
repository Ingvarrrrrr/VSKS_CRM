# -*- coding: utf-8 -*-
"""Тесты выгрузки оригинального бланка АО-1 (.docx), чистого 1-листового Excel «Позиции (для 1С)» (.xlsx) и локального МТС-эмбеддера."""
from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import Decimal
import gzip
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from docx import Document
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
from app.services.documents.advance_report_ao1_docx import build_advance_report_ao1_docx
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


def _collect_docx_text(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text.strip())
    return "\n".join(parts)


def test_ao1_docx_original_blank_and_xlsx_1c_only(monkeypatch):
    """Выгрузка АО-1 (.docx) сохраняет 4 таблицы оригинального бланка, а .xlsx содержит только 1 лист «Позиции (для 1С)»."""
    ctr_shop = SimpleNamespace(
        id=50, name='ООО "Интернет Решения"',
        full_name='Общество с ограниченной ответственностью "Интернет Решения"', inn="7704217370",
    )
    ev = SimpleNamespace(id=70, name="Форум добровольцев")
    feo_cat = SimpleNamespace(id=80, name="Канцтовары и ГСМ")

    r1 = SimpleNamespace(
        id=901, purchase_id=500, fiscal_document_number=10042,
        receipt_datetime=datetime(2026, 12, 10, 14, 30),
        total_sum=Decimal("3200.00"), seller_name='Общество с ограниченной ответственностью "Интернет Решения"', seller_inn="7704217370",
    )
    it1 = SimpleNamespace(
        id=1, purchase_id=500, receipt_id=901, contractor_id=50, contractor=ctr_shop, contractor_inn="7704217370",
        feo_category_id=80, feo_category=feo_cat, event_id=70, event=ev, product=None,
        item_name="Бумага А4", item_type="товар", unit="пачка",
        quantity=Decimal("2"), unit_price=Decimal("500.00"), total_price=Decimal("1000.00"),
        okpd2_code="17.12.14.119", kosgu_code="346", debit_account="10.06",
    )
    it2 = SimpleNamespace(
        id=2, purchase_id=500, receipt_id=901, contractor_id=50, contractor=ctr_shop, contractor_inn="7704217370",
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
        "«ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ» (ВСКС)"
    )
    meta_kwargs = dict(
        org_name=long_org_name,
        org_okpo="12345678",
        dept_name="Отдел МТО",
        director_pos="Директор",
        director_fio="Иванов Иван Иванович",
        chief_accountant_fio="Сидорова Анна Петровна",
        accountable_fio="Петров Пётр Петрович",
        accountable_position="Специалист",
        accountable_tab_number="0042",
        event_names={70: "Форум добровольцев"},
        contractor_names={50: 'Общество с ограниченной ответственностью "Интернет Решения"'},
        contractor_inns={50: "7704217370"},
        feo_names={80: "Канцтовары и ГСМ"},
    )

    docx_bytes = build_advance_report_ao1_docx(purchase, receipts=[r1], **meta_kwargs)
    doc = Document(BytesIO(docx_bytes))
    assert len(doc.tables) == 4
    t0, t3 = doc.tables[0], doc.tables[3]
    assert len(t0.rows) == 28
    assert len(t3.rows) == 32  # 24 родных пустых строки R07..R30 + шапка + Итого

    full_txt = _collect_docx_text(doc)
    expected_compact_org = "ВОМО «ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ» (ВСКС)"
    assert expected_compact_org in t0.rows[2].cells[0].text
    org_runs = [r for r in t0.rows[2].cells[0].paragraphs[0].runs if expected_compact_org in r.text]
    assert org_runs and org_runs[0].font.size.pt <= 7.5
    assert t0.rows[2].cells[11].text.strip() == "12345678"

    # Блок Номер / Дата / УТВЕРЖДАЮ на лицевой стороне без сдвига merged-ячеек
    assert t0.rows[6].cells[4].text.strip() == "Номер"
    assert t0.rows[6].cells[5].text.strip() == "Дата"
    assert t0.rows[7].cells[4].text.strip() == "777"
    assert t0.rows[7].cells[5].text.strip() == "11.12.2026"
    assert "Отчет в сумме" in t0.rows[5].cells[4].text
    assert "три тысячи восемьсот пятьдесят рублей 50 копеек" in t0.rows[5].cells[4].text
    assert "3 850" in t0.rows[6].cells[8].text and "руб." in t0.rows[6].cells[8].text and "50" in t0.rows[6].cells[8].text
    assert "Руководитель" in t0.rows[7].cells[8].paragraphs[0].text
    assert "Директор" in t0.rows[7].cells[8].paragraphs[0].text
    assert "должность" in t0.rows[7].cells[8].paragraphs[1].text
    assert "Иванов И.И." in t0.rows[8].cells[8].text
    assert "«11» декабря 2026 г." in t0.rows[10].cells[0].text

    # Подчёркивания значений в строках шапки
    assert any(r.underline and "Отдел МТО" in r.text for r in t0.rows[12].cells[0].paragraphs[0].runs)
    assert any(r.underline and "Петров Пётр Петрович" in r.text for r in t0.rows[13].cells[0].paragraphs[0].runs)
    assert t0.rows[13].cells[13].text.strip() == "0042"
    assert any(r.underline and "Специалист" in r.text for r in t0.rows[15].cells[0].paragraphs[0].runs)
    assert any(r.underline and "Закупка материалов и ГСМ на форум" in r.text for r in t0.rows[15].cells[0].paragraphs[0].runs)

    # Левая таблица: подписи сохранены, суммы строго в столбце 3
    assert "1а." in t0.rows[21].cells[0].text
    assert "2." in t0.rows[22].cells[0].text
    assert "Итого получено" in t0.rows[24].cells[0].text
    assert "Израсходовано" in t0.rows[25].cells[0].text
    assert t0.rows[20].cells[3].text.strip() == "5 000,00"
    assert t0.rows[24].cells[3].text.strip() == "5 000,00"
    assert t0.rows[25].cells[3].text.strip() == "3 850,50"
    assert t0.rows[26].cells[3].text.strip() == "1 149,50"
    assert t0.rows[27].cells[3].text.strip() == "0,00"

    # Правая таблица «Бухгалтерская запись»: шапка цела, дебет в 7/9, кредит в 10/12
    assert "дебет" in t0.rows[18].cells[7].text
    assert "кредит" in t0.rows[18].cells[10].text
    assert "счет" in t0.rows[19].cells[7].text
    assert "счет" in t0.rows[19].cells[10].text
    assert t0.rows[20].cells[7].text.strip() == "10.06"
    assert t0.rows[20].cells[9].text.strip() == "1 000,00"
    assert t0.rows[20].cells[10].text.strip() == "71"
    assert t0.rows[20].cells[12].text.strip() == "1 000,00"
    assert t0.rows[21].cells[7].text.strip() == "10.09"
    assert t0.rows[21].cells[9].text.strip() == "2 200,00"
    assert t0.rows[21].cells[10].text.strip() == "71"
    assert t0.rows[21].cells[12].text.strip() == "2 200,00"
    assert t0.rows[22].cells[7].text.strip() == "26"
    assert t0.rows[22].cells[9].text.strip() == "650,50"
    assert t0.rows[22].cells[10].text.strip() == "71"
    assert t0.rows[22].cells[12].text.strip() == "650,50"

    assert "3 850,50" in full_txt
    assert "3 850 руб. 50 коп." in full_txt
    assert "10042" in full_txt
    assert 'Кассовый чек, ООО "Интернет Решения"' in full_txt
    assert "Без чека (прочие расходы)" in full_txt
    assert "[КОСГУ" not in full_txt
    assert "Мероприятие:" not in full_txt
    assert t3.rows[-1].cells[5].text.strip() == "3 850,50"
    assert t3.rows[-1].cells[7].text.strip() == "3 850,50"

    buf = build_advance_report_ao1_xlsx(purchase, receipts=[r1], **meta_kwargs)
    wb = openpyxl.load_workbook(buf, data_only=True)
    assert wb.sheetnames == ["Позиции (для 1С)"]
    ws_rows = list(wb["Позиции (для 1С)"].iter_rows(values_only=True))
    assert ws_rows[0] == (
        "№", "Чек (№ ФД)", "Дата чека", "Контрагент", "ИНН контрагента",
        "Наименование", "Тип", "Ед. изм.", "Кол-во", "Цена", "Сумма",
        "ОКПД2", "КОСГУ", "Счёт дебета", "Мероприятие", "Категория ФЭО",
    )
    assert len(ws_rows) == 5
    assert ws_rows[1][11:14] == ("17.12.14.119", "346", "10.06")
    assert ws_rows[4][0] == "Итого"
    assert float(ws_rows[4][10]) == pytest.approx(expected_total)

    class _FakeExportDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from purchase_receipts" in sql:
                return _FakeResult([r1])
            return _FakeResult([])

    monkeypatch.setattr(ac_router, "ensure_purchase_visible", AsyncMock(return_value=purchase))
    monkeypatch.setattr(ac_router, "_load_ao1_metadata", AsyncMock(return_value=meta_kwargs))

    user = _make_user(role="superadmin")
    app = _build_app(_FakeExportDb(), lambda: user)
    client = TestClient(app)

    resp_docx = client.get("/api/purchases/500/advance-report-ao1.docx")
    assert resp_docx.status_code == 200
    assert "wordprocessingml.document" in resp_docx.headers["content-type"]
    cd_docx = resp_docx.headers.get("content-disposition", "")
    assert 'filename="AO-1_' in cd_docx and '.docx"' in cd_docx
    assert "filename*=UTF-8''" in cd_docx
    doc_http = Document(BytesIO(resp_docx.content))
    assert len(doc_http.tables) == 4
    assert 'Кассовый чек, ООО "Интернет Решения"' in _collect_docx_text(doc_http)

    resp_xlsx = client.get("/api/purchases/500/advance-report-ao1.xlsx")
    assert resp_xlsx.status_code == 200
    assert "spreadsheetml.sheet" in resp_xlsx.headers["content-type"]
    wb_http = openpyxl.load_workbook(BytesIO(resp_xlsx.content), data_only=True)
    assert wb_http.sheetnames == ["Позиции (для 1С)"]


def test_ao1_docx_and_xlsx_endpoints_without_metadata_mock_and_overflow_rows(monkeypatch):
    """Проверка реального _load_ao1_metadata с None-полями и клонирования строк оборотной стороны (>24 чеков)."""
    receipts = [
        SimpleNamespace(
            id=900 + i, purchase_id=600, fiscal_document_number=(None if i == 0 else 202600 + i),
            receipt_datetime=(None if i == 0 else datetime(2026, 12, 20, 10, 15)),
            total_sum=Decimal("100.00"),
            seller_name=('Общество с ограниченной ответственностью "Интернет Решения"' if i == 1 else None),
            seller_inn="7704217370",
        )
        for i in range(26)
    ]
    items = [
        SimpleNamespace(
            id=i + 1, purchase_id=600, receipt_id=receipts[i].id, contractor_id=None, contractor=None, contractor_inn=None,
            feo_category_id=None, feo_category=None, event_id=None, event=None, product=None,
            item_name=("Доставка" if i == 1 else f"Товар {i + 1}"),
            item_type=("услуга" if i == 1 else "товар"),
            unit="шт.", quantity=Decimal("1"), unit_price=Decimal("100.00"), total_price=Decimal("100.00"),
            okpd2_code=("53.20.11.190" if i == 1 else None),
            kosgu_code=("222" if i == 1 else None),
            debit_account=("26" if i == 1 else "10.09"),
        )
        for i in range(26)
    ]
    purchase = SimpleNamespace(
        id=600, purchase_method="advance", purchase_number=None, registry_number="РЕЕ-2026-00600",
        subsidy_id=None, feo_category_id=None, event_id=None, event=None,
        subject=None, item_name=None, advance_amount=None,
        contract_date=None, procurement_planned_date=None,
        reimbursement_user_id=None, assigned_user_id=None,
        items=items,
    )

    class _FakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from purchase_receipts" in sql:
                return _FakeResult(receipts)
            return _FakeResult([])

    monkeypatch.setattr(ac_router, "ensure_purchase_visible", AsyncMock(return_value=purchase))
    user = _make_user(role="superadmin")
    app = _build_app(_FakeDb(), lambda: user)
    client = TestClient(app)

    resp_docx = client.get("/api/purchases/600/advance-report-ao1.docx")
    assert resp_docx.status_code == 200
    doc = Document(BytesIO(resp_docx.content))
    assert len(doc.tables) == 4
    assert len(doc.tables[3].rows) == 34  # 7 шапка + 26 строк + 1 Итого
    assert doc.tables[3].rows[-1].cells[5].text.strip() == "2 600,00"
    assert 'Кассовый чек, ООО "Интернет Решения"' in _collect_docx_text(doc)

    resp_xlsx = client.get("/api/purchases/600/advance-report-ao1.xlsx")
    assert resp_xlsx.status_code == 200
    wb = openpyxl.load_workbook(BytesIO(resp_xlsx.content), data_only=True)
    assert wb.sheetnames == ["Позиции (для 1С)"]
    ws_rows = list(wb["Позиции (для 1С)"].iter_rows(values_only=True))
    assert ws_rows[1][1] == "#900"
    assert ws_rows[2][6] == "Услуга"
    assert float(ws_rows[-1][10]) == pytest.approx(2600.0)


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
    cases = [
        ("Пусковое устройство для автомобиля Green Keeper 12В, бустер автомобильный, пуско-зарядное устройство, с компрессором", "товар"),
        ("Пусковое зарядное устройство с компрессором портативное / Бустер автомобильный пусковой с компрессором", "товар"),
        ("Восстановитель щеток стеклоочистителя автомобиля, инструмент для ремонта и восстановления резинок дворников, точилка для щеток стеклоочистителя", "товар"),
        ("Доставка", "товар"),
        ("Обработка заказа в пункте выдачи", "товар"),
        ("Аванс по накладной №10321594794", "товар"),
        ("Циркуляционный насос 20 Вт, 13.5 л/мин, 5 м", "товар"),
        ("Уникальный неведомый прибор абвгд", "товар"),
    ]
    res_list = [asyncio.run(ac_service.resolve_accounting_codes_for_item(db, name, kind)) for name, kind in cases]
    (c_starter, prov1), (c_booster, _), (c_wipers, _), (c_delivery, _), (c_pickup, _), (c_cdek, _), (c_pump, _), (c_unknown, _) = res_list

    assert prov1 in ("mts_embedder", "fallback")
    assert c_starter["okpd2_code"] and not c_starter["okpd2_code"].startswith(("27.90.11", "01.", "02.")) and c_starter["kosgu_code"] == "346"
    assert c_booster["okpd2_code"] and not c_booster["okpd2_code"].startswith(("27.90.11", "01.", "02.")) and c_booster["kosgu_code"] == "346"
    assert c_wipers["okpd2_code"] == "29.31.23.120" and c_wipers["kosgu_code"] == "346"
    assert c_delivery["okpd2_code"] == "53.20.11.190" and c_delivery["kosgu_code"] == "222"
    assert c_pickup["okpd2_code"] and c_pickup["okpd2_code"].startswith(("53.20", "52.29")) and not c_pickup["okpd2_code"].startswith("96.09")
    assert c_pickup["kosgu_code"] in ("222", "226") and c_pickup["debit_account"] == "26"
    assert c_cdek["okpd2_code"] and c_cdek["okpd2_code"].startswith(("53.20", "52.29")) and c_cdek["kosgu_code"] in ("222", "226") and c_cdek["debit_account"] == "26"
    assert c_pump["okpd2_code"] and c_pump["okpd2_code"].startswith("28.13") and not c_pump["okpd2_code"].startswith("24.20")
    assert c_pump["kosgu_code"] == "346" and c_pump["debit_account"] in ("10.05", "10.09")
    assert c_unknown["okpd2_code"] is None


def test_ao1_docx_header_geometry_and_employee_user_id_query(monkeypatch):
    """Проверяет 1-строчность/отступы/табы/подчёркивания шапки АО-1 и выбор подотчётного лица через employee_user_id."""
    from docx.oxml.ns import qn

    it = SimpleNamespace(
        id=1, purchase_id=701, receipt_id=None, contractor_id=None, contractor=None, contractor_inn=None,
        feo_category_id=None, feo_category=None, event_id=None, event=None, product=None,
        item_name="Оборудование", item_type="товар", unit="шт.", quantity=Decimal("1"),
        unit_price=Decimal("22965.71"), total_price=Decimal("22965.71"),
        okpd2_code="26.20.11.110", kosgu_code="310", debit_account="10.09",
    )
    purchase = SimpleNamespace(
        id=701, purchase_method="advance", purchase_number=12, registry_number="РЕЕ-12",
        subsidy_id=None, feo_category_id=None, event_id=None, event=None,
        subject="Закупка расходных материалов для проведения регионального форума спасателей ВСКС",
        advance_amount=Decimal("25000.00"), contract_date=datetime(2026, 12, 24).date(),
        procurement_planned_date=None, reimbursement_user_id=1, assigned_user_id=1, items=[it],
    )
    doc = Document(BytesIO(build_advance_report_ao1_docx(
        purchase, receipts=[],
        org_name='ВСЕРОССИЙСКАЯ ОБЩЕСТВЕННАЯ МОЛОДЕЖНАЯ ОРГАНИЗАЦИЯ «ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ» (ВСКС)',
        org_okpo="12345678", dept_name="отдел МТО", director_pos="ПРЕЗИДЕНТ",
        director_fio="Козеев Евгений Викторович", chief_accountant_fio="Сидорова Анна Петровна",
        accountable_fio="Иванов Сергей Александрович", accountable_position="Водитель", accountable_tab_number="0099",
    )))
    t0 = doc.tables[0]

    p_org = t0.rows[2].cells[0].paragraphs[0]
    assert not p_org._p.findall(f".//{qn('w:pict')}")
    org_runs = [r for r in p_org.runs if "ВСКС" in r.text]
    assert org_runs and org_runs[0].underline and "\u00A0" in org_runs[0].text and org_runs[0].font.size.pt <= 7.5

    p_utv = t0.rows[5].cells[4].paragraphs[0]
    assert p_utv.paragraph_format.left_indent.twips > 1985
    utv_runs = [r for r in p_utv.runs if "двадцать две тысячи" in r.text]
    assert utv_runs and utv_runs[0].font.size.pt <= 6.5

    p_sum = t0.rows[6].cells[8].paragraphs[0]
    assert p_sum.paragraph_format.left_indent.twips > 0
    assert any(r.underline and "22 965" in r.text and "\u00A0" in r.text for r in p_sum.runs)
    assert any(r.underline and "71" in r.text and "\u00A0" in r.text for r in p_sum.runs)

    p_dir_pos, p_dir_sig = t0.rows[7].cells[8].paragraphs[0], t0.rows[8].cells[8].paragraphs[0]
    assert [ts.position.twips for ts in p_dir_pos.paragraph_format.tab_stops] == [2830]
    assert [ts.position.twips for ts in p_dir_sig.paragraph_format.tab_stops] == [1657, 3950]
    assert any(r.underline and "ПРЕЗИДЕНТ" in r.text for r in p_dir_pos.runs)
    assert any(r.underline and "Козеев Е.В." in r.text for r in p_dir_sig.runs)

    assert any(r.underline and "отдел МТО" in r.text and "\u00A0" * 10 in r.text for r in t0.rows[12].cells[0].paragraphs[0].runs)
    assert any(r.underline and "Иванов Сергей Александрович" in r.text and "\u00A0" * 5 in r.text for r in t0.rows[13].cells[0].paragraphs[0].runs)
    r15_runs = [r for r in t0.rows[15].cells[0].paragraphs[0].runs if "регионального форума" in r.text]
    assert r15_runs and r15_runs[0].underline and r15_runs[0].font.size.pt <= 7.5

    target_emp = SimpleNamespace(id=42, username="emp42", full_name="Смирнов Алексей Викторович", position="Старший механик", department="Гараж", tab_number="ТБ-42", driver_tab_number=None)
    default_emp = SimpleNamespace(id=1, username="emp1", full_name="Дефолтный", position="Менеджер", department="Склад", tab_number=None, driver_tab_number="0001")

    class _EmpFakeDb:
        async def execute(self, stmt):
            sql = str(stmt).lower()
            if "from purchases" in sql:
                return _FakeResult([purchase])
            if "from users" in sql:
                uid = next((v for v in stmt.compile().params.values() if isinstance(v, int)), None)
                return _FakeResult([target_emp] if uid == 42 else ([default_emp] if uid == 1 else []))
            return _FakeResult([])

    monkeypatch.setattr(ac_router, "ensure_purchase_visible", AsyncMock(return_value=purchase))
    client = TestClient(_build_app(_EmpFakeDb(), lambda: _make_user(role="superadmin")))
    resp_emp = client.get("/api/purchases/701/advance-report-ao1.docx?employee_user_id=42")
    assert resp_emp.status_code == 200
    t0_emp = Document(BytesIO(resp_emp.content)).tables[0]
    assert "Гараж" in t0_emp.rows[12].cells[0].text and "Смирнов Алексей Викторович" in t0_emp.rows[13].cells[0].text
    assert t0_emp.rows[13].cells[13].text.strip() == "ТБ-42" and "Старший механик" in t0_emp.rows[15].cells[0].text
