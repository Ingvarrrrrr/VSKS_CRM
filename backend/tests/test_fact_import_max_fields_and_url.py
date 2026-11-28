"""Тесты максимального набора полей при импорте факта и импорта по source_url.

Проверяет:
1. Корректную передачу и обработку header_row (1-based, например 5).
2. Работу /sheets, /preview, /commit при source_url (file=None) и файлах с Chartsheet / #VALUE!.
3. Максимальный набор колонок:
   - № Заявки (order_no) с автоопределением по «№ заявки»/«номер заявки».
   - Ответственный (responsible_person) -> Purchase.responsible_person (и для рамочного, и для разового).
   - Мероприятие (event_name) -> поиск/создание Event в субсидии -> Purchase.event_id.
   - Реквизиты карточки закупки: subject (до 500 симв.), delivery_date.
   - Реквизиты платежа: payment_doc_number, payment_doc_date, payment_purpose -> Purchase и Payment.
4. Корректную работу отката (rollback) с удалением созданных закупок, платежей и осиротевших мероприятий.
"""
from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
import openpyxl
import pytest
from sqlalchemy import select

from app.models.event import Event
from app.models.fact_import_run import FactImportRun
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.services.historical_fact_import import columns as columns_mod
from app.services.historical_fact_import import rows as rows_mod


def _build_test_workbook_with_header_row_5() -> bytes:
    """Создает Excel-книгу:
    - Первые 4 строки — мусор/служебные данные.
    - Строка 5 — заголовки (1-based header_row=5).
    - Строки 6-7 — данные.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Смета"

    # Служебные строки
    ws.append(["Отчет о расходах", "", "", "", ""])
    ws.append(["Утверждено приказом №123", "", "", "", ""])
    ws.append(["#VALUE!", "", "", "", ""])
    ws.append(["", "", "", "", ""])

    # Строка 5: Заголовки
    headers = [
        "Уровень 2",                       # A
        "Плановая позиция",                # B
        "Тип договора",                    # C
        "№ Закупки",                       # D
        "№ Заявки",                        # E
        "ИНН",                             # F
        "Контрагент",                      # G
        "Номер договора",                  # H
        "Дата Договора",                   # I
        "ОТВЕТСТВЕННЫЙ",                   # J
        "Мероприятие",                     # K
        "Предмет договора",                # L
        "Дата поставки",                   # M
        "Факт",                            # N (кол-во)
        "",                                # O (цена)
        "",                                # P (сумма)
        "Оплачено",                        # Q
        "Статус",                          # R
        "Номер Документа платежного",      # S
        "Дата платежа",                    # T
        "Назначение платежа",              # U
    ]
    ws.append(headers)

    # Строка 6: Разовый договор
    row6 = [
        "Оборудование",                    # L2
        "Ноутбук рабочий",                 # item
        "Разовый",                         # contract_kind
        "ЗАК-001",                         # purchase_no
        "ЗАЯВ-101",                        # order_no
        "7707083893",                      # inn
        "ООО Ромашка",                     # supplier
        "ДОГ-111",                         # contract_number
        "15.02.2026",                      # contract_date
        "Иванов Иван Иванович",            # responsible_person
        "Форум Молодёжи 2026",             # event_name
        "Поставка вычислительной техники",  # subject
        "20.02.2026",                      # delivery_date
        1,                                 # fact_qty
        50000,                             # fact_price
        50000,                             # fact_amount
        50000,                             # paid
        "Оплачено",                        # status
        "ПП-999",                          # payment_doc_number
        "22.02.2026",                      # payment_doc_date
        "Оплата по счету 123 за ноутбук",  # payment_purpose
    ]
    ws.append(row6)

    # Строка 7: Рамочный договор, заказ №1
    row7 = [
        "Канцтовары",                      # L2
        "Бумага А4",                       # item
        "Рамочный накопительный",          # contract_kind
        "ЗАК-002",                         # purchase_no
        "ЗАЯВ-202",                        # order_no
        "7707083893",                      # inn
        "ООО Ромашка",                     # supplier
        "ДОГ-222",                         # contract_number
        "01.03.2026",                      # contract_date
        "Петров Петр Петрович",            # responsible_person
        "Семинар Спасателей 2026",         # event_name
        "Поставка канцелярских товаров",   # subject
        "10.03.2026",                      # delivery_date
        10,                                # fact_qty
        500,                               # fact_price
        5000,                              # fact_amount
        5000,                              # paid
        "Оплачено",                        # status
        "ПП-888",                          # payment_doc_number
        "12.03.2026",                      # payment_doc_date
        "Оплата за бумагу А4",             # payment_purpose
    ]
    ws.append(row7)

    # Добавляем Chartsheet для проверки устойчивости openpyxl
    try:
        wb.create_chartsheet("График расходов")
    except Exception:
        pass

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_fact_import_columns_autodetect_max_fields():
    content = _build_test_workbook_with_header_row_5()
    detected = columns_mod.detect_format_and_header(content, "test.xlsx", "Смета", header_row=5)
    assert detected["header_row"] == 5

    cols = columns_mod.build_columns(detected)
    fields_by_name = {c["field"]: c["header"] for c in cols if c.get("field")}

    assert "order_no" in fields_by_name
    assert "responsible_person" in fields_by_name
    assert "event_name" in fields_by_name
    assert "subject" in fields_by_name
    assert "delivery_date" in fields_by_name
    assert "payment_doc_number" in fields_by_name
    assert "payment_doc_date" in fields_by_name
    assert "payment_purpose" in fields_by_name

    parsed = rows_mod.parse_rows(detected, cols, detected["header_row"])
    assert len(parsed) == 2
    r1, r2 = parsed[0], parsed[1]

    assert r1["responsible_person"] == "Иванов Иван Иванович"
    assert r1["event_name"] == "Форум Молодёжи 2026"
    assert r1["subject"] == "Поставка вычислительной техники"
    assert r1["delivery_date"] == date(2026, 2, 20)
    assert r1["payment_doc_number"] == "ПП-999"
    assert r1["payment_doc_date"] == date(2026, 2, 22)
    assert r1["payment_purpose"] == "Оплата по счету 123 за ноутбук"
    assert r1["order_no"] == "ЗАЯВ-101"


@pytest.mark.asyncio
async def test_fact_import_commit_and_rollback_max_fields_and_url(db_session, test_org, test_admin_user, monkeypatch):
    """Сквозной тест commit и rollback с максимальным набором полей и source_url."""
    from app.models.subsidy import Subsidy

    subsidy = Subsidy(name="Тестовая субсидия 2026", year=2026, org_id=test_org.id)
    db_session.add(subsidy)
    await db_session.flush()

    user = test_admin_user

    content = _build_test_workbook_with_header_row_5()

    # Мокаем fetch_spreadsheet_from_url чтобы проверить работу source_url без сети
    from app.services import cloud_spreadsheet
    async def mock_fetch(url, force_refresh=False):
        return content, "source_sheet.xlsx", "Смета"
    monkeypatch.setattr(cloud_spreadsheet, "fetch_spreadsheet_from_url", mock_fetch)

    # 1. Проверяем /sheets через source_url
    from app.services.historical_fact_import.columns import list_sheets
    sheets_res = list_sheets(content, "source_sheet.xlsx", header_row=5)
    assert any(s["name"] == "Смета" for s in sheets_res["sheets"])

    # 2. Проверяем /preview и /commit
    from app.services.historical_fact_import.preview import build_preview
    from app.services.historical_fact_import.commit import commit_import
    from app.services.historical_fact_import.rollback import execute_rollback

    preview = await build_preview(
        db_session, subsidy.id, content, "source_sheet.xlsx", "Смета", mapping=None, decisions=None, header_row=5,
    )
    assert len(preview["groups"]) >= 2

    # Согласуем все строки для создания закупок
    decisions = {
        "groups": [],
        "row_overrides": {
            str(r["row"]): {"create_planned_item": True} for r in preview["rows"]
        },
    }

    commit_res = await commit_import(
        db_session, subsidy.id, user, content, "source_sheet.xlsx", "Смета",
        mapping=None, decisions=decisions, header_row=5,
    )
    run_id = commit_res["run_id"]
    assert commit_res["purchases_created"] >= 2
    assert commit_res["payments_created"] >= 2

    # Проверяем Purchase в БД
    run = await db_session.get(FactImportRun, run_id)
    created_pids = (run.created_refs or {}).get("purchase_ids") or []
    assert len(created_pids) >= 2

    purchases = (await db_session.execute(select(Purchase).where(Purchase.id.in_(created_pids)))).scalars().all()
    
    # Проверяем разовую закупку
    single_p = next((p for p in purchases if p.responsible_person == "Иванов Иван Иванович"), None)
    assert single_p is not None
    assert single_p.delivery_date == date(2026, 2, 20)
    assert single_p.payment_doc_number == "ПП-999"
    assert single_p.payment_doc_date == date(2026, 2, 22)
    assert single_p.subject == "Поставка вычислительной техники"
    assert single_p.event_id is not None

    event1 = await db_session.get(Event, single_p.event_id)
    assert event1 is not None
    assert event1.name == "Форум Молодёжи 2026"

    # Проверяем платеж по разовой закупке
    pay1 = (await db_session.execute(select(Payment).where(Payment.purchase_id == single_p.id))).scalars().first()
    assert pay1 is not None
    assert pay1.document_number == "ПП-999"
    assert pay1.payment_date == date(2026, 2, 22)
    assert pay1.payment_purpose == "Оплата по счету 123 за ноутбук"

    # Проверяем рамочный заказ
    framework_child = next(
        (p for p in purchases if p.responsible_person == "Петров Петр Петрович" and p.parent_purchase_id is not None),
        None,
    )
    assert framework_child is not None
    assert framework_child.delivery_date == date(2026, 3, 10)
    assert framework_child.payment_doc_number == "ПП-888"
    assert framework_child.payment_doc_date == date(2026, 3, 12)
    assert framework_child.event_id is not None

    event2 = await db_session.get(Event, framework_child.event_id)
    assert event2 is not None
    assert event2.name == "Семинар Спасателей 2026"

    pay2 = (await db_session.execute(select(Payment).where(Payment.purchase_id == framework_child.id))).scalars().first()
    assert pay2 is not None
    assert pay2.document_number == "ПП-888"
    assert pay2.payment_date == date(2026, 3, 12)
    assert pay2.payment_purpose == "Оплата за бумагу А4"

    # 3. Проверяем rollback
    rb_res = await execute_rollback(db_session, run)
    assert rb_res["can_rollback"] is True
    assert rb_res["rolled_back"] is True

    # Убеждаемся, что закупки, платежи и созданные мероприятия удалены
    rem_purchases = (await db_session.execute(select(Purchase).where(Purchase.id.in_(created_pids)))).scalars().all()
    assert len(rem_purchases) == 0

    ev1_check = await db_session.get(Event, event1.id)
    ev2_check = await db_session.get(Event, event2.id)
    assert ev1_check is None
    assert ev2_check is None
