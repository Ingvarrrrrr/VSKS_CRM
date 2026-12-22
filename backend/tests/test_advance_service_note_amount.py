# -*- coding: utf-8 -*-
"""Регрессионные тесты фактической суммы к возмещению в СЗ на аванс (service_note_advance).

Проверяет, что `acceptance_doc_amount` берётся по фактическим оставшимся позициям
`p.items`, а не по устаревшей полной сумме чека из `p.acceptance_docs`.
"""
from decimal import Decimal
from types import SimpleNamespace

from app.services.documents.contexts import _build_acceptance_doc_context


def _make_advance_purchase(items, docs=None, purchase_method="advance"):
    if docs is None:
        docs = [
            {
                "type": "Чек",
                "name": "Чек №1",
                "number": "101",
                "date": "2026-12-10",
                "amount": 30000.00,
                "receipt_id": 101,
            },
            {
                "type": "Чек",
                "name": "Чек №2",
                "number": "102",
                "date": "2026-12-11",
                "amount": 27134.88,
                "receipt_id": 102,
            },
        ]
    return SimpleNamespace(
        purchase_method=purchase_method,
        acceptance_docs=docs,
        acceptance_doc_name=None,
        acceptance_doc_number=None,
        acceptance_doc_date=None,
        acceptance_doc_amount=Decimal("57134.88"),
        contract_price=Decimal("57134.88"),
        planned_total_price=Decimal("57134.88"),
        total_nmck=Decimal("57134.88"),
        items=items,
    )


def test_advance_service_note_uses_remaining_items_sum_all_and_by_index():
    """2 чека на 57 134,88, в позициях осталось 25 000,00 + 26 097,30 = 51 097,30."""
    items = [
        SimpleNamespace(total_price=Decimal("15000.00"), quantity=1, unit_price=15000, receipt_id=101),
        SimpleNamespace(total_price=Decimal("10000.00"), quantity=1, unit_price=10000, receipt_id=101),
        SimpleNamespace(total_price=Decimal("26097.30"), quantity=1, unit_price=26097.30, receipt_id=102),
    ]
    p = _make_advance_purchase(items)

    ctx_all = _build_acceptance_doc_context(p, "service_note_advance", None)
    assert ctx_all["acceptance_doc_amount"] == "51 097,30"

    ctx_both = _build_acceptance_doc_context(p, "service_note_advance", "0,1")
    assert ctx_both["acceptance_doc_amount"] == "51 097,30"

    ctx_first = _build_acceptance_doc_context(p, "service_note_advance", "0")
    assert ctx_first["acceptance_doc_amount"] == "25 000,00"
    assert ctx_first["acceptance_doc_number"] == "101"

    ctx_second = _build_acceptance_doc_context(p, "service_note_advance", "1")
    assert ctx_second["acceptance_doc_amount"] == "26 097,30"
    assert ctx_second["acceptance_doc_number"] == "102"


def test_advance_service_note_selected_receipt_with_all_items_deleted_returns_zero():
    """Если из выбранного чека удалили все позиции — сумма 0,00, без отката к сумме чека."""
    items = [
        SimpleNamespace(total_price=Decimal("26097.30"), quantity=1, unit_price=26097.30, receipt_id=102),
    ]
    p = _make_advance_purchase(items)

    ctx_first = _build_acceptance_doc_context(p, "service_note_advance", "0")
    assert ctx_first["acceptance_doc_amount"] == "0,00"


def test_advance_service_note_legacy_items_without_receipt_id_and_manual_doc():
    """Legacy-отчёт без receipt_id у позиций + ручной документ без receipt_id."""
    legacy_items = [
        SimpleNamespace(total_price=None, quantity=Decimal("2"), unit_price=Decimal("1250.50"), receipt_id=None),
    ]
    p_legacy = _make_advance_purchase(legacy_items)
    ctx_legacy = _build_acceptance_doc_context(p_legacy, "service_note_advance", "0")
    assert ctx_legacy["acceptance_doc_amount"] == "2 501,00"

    docs_mixed = [
        {"type": "Чек", "name": "Чек №1", "number": "101", "date": "2026-12-10", "amount": 30000.00, "receipt_id": 101},
        {"type": "Квитанция", "name": "Квитанция", "number": "К-2", "date": "2026-12-11", "amount": 1500.00},
    ]
    mixed_items = [
        SimpleNamespace(total_price=Decimal("25000.00"), quantity=1, unit_price=25000, receipt_id=101),
    ]
    p_mixed = _make_advance_purchase(mixed_items, docs=docs_mixed)
    assert _build_acceptance_doc_context(p_mixed, "service_note_advance", "1")["acceptance_doc_amount"] == "1 500,00"
    assert _build_acceptance_doc_context(p_mixed, "service_note_advance", "0")["acceptance_doc_amount"] == "25 000,00"


def test_non_advance_purchase_keeps_acceptance_docs_amount_behavior():
    """Для обычной (не-авансовой) закупки поведение _build_acceptance_doc_context не меняется."""
    items = [
        SimpleNamespace(total_price=Decimal("25000.00"), quantity=1, unit_price=25000, receipt_id=101),
        SimpleNamespace(total_price=Decimal("26097.30"), quantity=1, unit_price=26097.30, receipt_id=102),
    ]
    p = _make_advance_purchase(items, purchase_method="single")

    ctx_all = _build_acceptance_doc_context(p, "service_note_payment", None)
    assert ctx_all["acceptance_doc_amount"] == "57 134,88"

    ctx_first = _build_acceptance_doc_context(p, "service_note_payment", "0")
    assert ctx_first["acceptance_doc_amount"] == "30 000,00"
