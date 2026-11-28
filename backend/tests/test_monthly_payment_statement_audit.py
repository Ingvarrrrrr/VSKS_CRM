"""Тесты аудита платёжных колонок таблицы и защиты от ВПР-клонов при импорте факта.

ПРАВИЛО №5: < 500 строк.
Проверяет:
1) Импорт факта с двумя ежемесячными строками (Апрель 50 000 ₽ и Май 50 000 ₽),
   где таблица ошибочно подставила ПП №120 от 15.04.2026 по акту №4 в обе строки,
   а в BankPayment лежат два разных платежа (ПП №120 и ПП №185):
   - statement_audit в /preview (выявление клона, подбор ПП №185);
   - защита от клона в /commit (майская закупка не получает фальшивых реквизитов,
     сохраняет suspect_sheet_payment в PurchaseEvent);
   - диагностика в build_statement_table_audit;
   - корректная привязка через create_payments_from_bank без задвоения сумм.
2) Замещение ошибочного ПП №999 из таблицы реальным ПП №185 из выписки без задвоения.
"""
from __future__ import annotations

import io
import uuid
from datetime import date
from decimal import Decimal
import openpyxl
import pytest
from sqlalchemy import select

from app.models.bank_statement import BankPayment
from app.models.fact_import_run import FactImportRun
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_event import PurchaseEvent
from app.models.subsidy import Subsidy
from app.services.historical_fact_import.preview import build_preview
from app.services.historical_fact_import.commit import commit_import
from app.services.purchase_payments import create_payments_from_bank
from app.services.statement_table_audit import build_statement_table_audit


def _build_monthly_workbook() -> bytes:
    """Книга с двумя строками помесячной уборки: апрель и май, где май клонирует апрель."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Лист1"

    headers = [
        "Уровень 2",
        "Плановая позиция",
        "№ Закупки",
        "ИНН",
        "Поставщик",
        "Факт",
        "",
        "",
        "Оплачено",
        "Статус",
        "Номер Документа платежного",
        "Дата платежа",
        "Назначение платежа",
    ]
    ws.append(headers)

    # Строка 1: Апрель
    ws.append([
        "Уборка",
        "Уборка помещений (апрель 2026)",
        "ЗАК-001",
        "7707083893",
        "ООО Клининг",
        1,
        50000,
        50000,
        50000,
        "Оплачено",
        "120",
        "15.04.2026",
        "Оплата по акту №4 от 10.04.2026 за апрель 2026",
    ])

    # Строка 2: Май (ошибочно подставлен тот же ПП №120 и акт №4 за апрель через ВПР)
    ws.append([
        "Уборка",
        "Уборка помещений (май 2026)",
        "ЗАК-002",
        "7707083893",
        "ООО Клининг",
        1,
        50000,
        50000,
        50000,
        "Оплачено",
        "120",
        "15.04.2026",
        "Оплата по акту №4 от 10.04.2026 за апрель 2026",
    ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_monthly_payment_statement_audit_and_commit(db_session, test_org, test_admin_user):
    """Сквозной тест аудита, защиты от клона в commit и подбора выписки."""
    subsidy = Subsidy(
        name=f"Субсидия Клининг-{uuid.uuid4().hex[:6]}",
        year=2026,
        org_id=test_org.id,
        agreement_number="091-10-2026-001",
    )
    db_session.add(subsidy)
    await db_session.flush()

    # Создаем 2 платежа в BankPayment: за апрель и за май
    bp_april = BankPayment(
        subsidy_id=subsidy.id,
        payment_number="120",
        payment_date=date(2026, 4, 15),
        amount=Decimal("50000"),
        payee_inn="7707083893",
        payee_name="ООО Клининг",
        purpose_text="Оплата по акту №4 от 10.04.2026 за апрель 2026",
        status="Исполнен",
        parsed_documents={"acts": [{"number": "4", "date": "10.04.2026"}]},
    )
    bp_may = BankPayment(
        subsidy_id=subsidy.id,
        payment_number="185",
        payment_date=date(2026, 5, 20),
        amount=Decimal("50000"),
        payee_inn="7707083893",
        payee_name="ООО Клининг",
        purpose_text="Оплата по акту №5 от 10.05.2026 за май 2026",
        status="Исполнен",
        parsed_documents={"acts": [{"number": "5", "date": "10.05.2026"}]},
    )
    db_session.add_all([bp_april, bp_may])
    await db_session.commit()

    content = _build_monthly_workbook()

    # 1. Проверяем /preview
    preview = await build_preview(
        db_session, subsidy.id, content, "cleaning.xlsx", "Лист1", mapping=None, decisions=None,
    )
    assert "statement_audit" in preview
    st_audit = preview["statement_audit"]
    assert st_audit["checked_count"] == 2
    assert st_audit["suspect_count"] >= 1

    # Проверяем найденные issues
    issues = st_audit["issues"]
    assert len(issues) >= 1
    may_issue = next(i for i in issues if i["row"] == 3)
    assert may_issue["kind"] in ("sheet_payment_duplicate", "sheet_payment_period_mismatch")
    assert may_issue["suggested_bank_payment"] is not None
    assert may_issue["suggested_bank_payment"]["id"] == bp_may.id
    assert may_issue["suggested_bank_payment"]["payment_number"] == "185"

    # 2. Проверяем /commit
    decisions = {
        "groups": [],
        "row_overrides": {
            str(r["row"]): {"create_planned_item": True} for r in preview["rows"]
        },
    }
    commit_res = await commit_import(
        db_session, subsidy.id, test_admin_user, content, "cleaning.xlsx", "Лист1",
        mapping=None, decisions=decisions,
    )
    assert commit_res["purchases_created"] == 2
    assert commit_res["payments_created"] == 2

    # Проверяем закупки в БД
    run = await db_session.get(FactImportRun, commit_res["run_id"])
    created_pids = (run.created_refs or {}).get("purchase_ids") or []
    assert len(created_pids) == 2

    purchases = (await db_session.execute(
        select(Purchase).where(Purchase.id.in_(created_pids)).order_by(Purchase.id.asc())
    )).scalars().all()

    pur_april = purchases[0]
    pur_may = purchases[1]

    pay_april = (await db_session.execute(
        select(Payment).where(Payment.purchase_id == pur_april.id)
    )).scalar_one()

    pay_may = (await db_session.execute(
        select(Payment).where(Payment.purchase_id == pur_may.id)
    )).scalar_one()

    # Апрель — валидная строка, реквизиты сохранились
    assert pay_april.document_number == "120"
    assert pay_april.basis_number == "4"
    assert pay_april.confirmed_by_statement is False

    # Май — подозрительная строка-клон: реквизиты очищены, осталась чистая заглушка
    assert pay_may.document_number is None
    assert pay_may.payment_date is None
    assert pay_may.payment_purpose is None
    assert pay_may.confirmed_by_statement is False

    # Проверяем, что исходные отброшенные реквизиты сохранены в PurchaseEvent.data["suspect_sheet_payment"]
    events = (await db_session.execute(
        select(PurchaseEvent).where(PurchaseEvent.purchase_id == pur_may.id)
    )).scalars().all()
    assert any("suspect_sheet_payment" in (e.data or {}) for e in events)

    # 3. Диагностика в build_statement_table_audit
    table_audit = await build_statement_table_audit(db_session, subsidy.id)
    assert table_audit["total_payments_checked"] >= 2
    # Для неподтвержденной закупки мая должен быть подобран bp_may
    may_tbl_issue = next((iss for iss in table_audit["issues"] if iss["purchase_id"] == pur_may.id), None)
    assert may_tbl_issue is not None
    assert may_tbl_issue["suggested_bank_payment"] is not None
    assert may_tbl_issue["suggested_bank_payment"]["id"] == bp_may.id

    # 4. Привязка обоих платежей из BankPayment через create_payments_from_bank
    res_april = await create_payments_from_bank(db_session, bp_april.id, [pur_april.id])
    res_may = await create_payments_from_bank(db_session, bp_may.id, [pur_may.id])

    assert len(res_april) == 1
    assert len(res_may) == 1

    await db_session.refresh(pay_april)
    await db_session.refresh(pay_may)

    # У апреля и мая РАЗНЫЕ document_number и basis_number
    assert pay_april.document_number == "120"
    assert pay_april.basis_number == "4"
    assert pay_april.confirmed_by_statement is True
    assert float(pay_april.amount) == 50000

    assert pay_may.document_number == "185"
    assert pay_may.basis_number == "5"
    assert pay_may.confirmed_by_statement is True
    assert float(pay_may.amount) == 50000


@pytest.mark.asyncio
async def test_find_manual_match_replaces_erroneous_doc_number(db_session, test_org):
    """Тест: ошибочный номер ПП №999 из таблицы замещается реальным ПП №185 из выписки без задвоения."""
    subsidy = Subsidy(name=f"Субсидия-Замещение-{uuid.uuid4().hex[:6]}", year=2026, org_id=test_org.id)
    db_session.add(subsidy)
    await db_session.flush()

    run = FactImportRun(subsidy_id=subsidy.id, filename="test.xlsx", status="committed")
    db_session.add(run)
    await db_session.flush()

    purchase = Purchase(subsidy_id=subsidy.id, status="paid")
    db_session.add(purchase)
    await db_session.flush()

    # Неподтвержденный платеж с ошибочным номером 999 из таблицы
    stub_999 = Payment(
        purchase_id=purchase.id,
        amount=Decimal("50000"),
        payment_source="manual",
        confirmed_by_statement=False,
        import_run_id=run.id,
        document_number="999",
        payment_date=date(2026, 5, 10),
        payment_purpose="Ошибочный платеж из таблицы",
    )
    db_session.add(stub_999)
    await db_session.commit()

    # Реальная платёжка из выписки
    bp_185 = BankPayment(
        import_id=None,
        payment_number="185",
        payment_date=date(2026, 5, 20),
        amount=Decimal("50000"),
        purpose_text="Оплата по акту №5 от 10.05.2026 за май 2026",
        parsed_documents={"acts": [{"number": "5", "date": "10.05.2026"}]},
    )
    db_session.add(bp_185)
    await db_session.commit()

    # Привязываем выписку
    created = await create_payments_from_bank(db_session, bp_185.id, [purchase.id])
    assert len(created) == 1
    assert created[0].id == stub_999.id

    # Проверяем, что в закупке ровно 1 платёж, реквизиты перезаписаны
    all_payments = (await db_session.execute(
        select(Payment).where(Payment.purchase_id == purchase.id)
    )).scalars().all()
    assert len(all_payments) == 1

    p = all_payments[0]
    assert p.confirmed_by_statement is True
    assert p.document_number == "185"
    assert p.payment_date == date(2026, 5, 20)
    assert p.basis_number == "5"
    assert float(p.amount) == 50000
