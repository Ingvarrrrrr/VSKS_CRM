# -*- coding: utf-8 -*-
"""Обязательная проверка заполненности договора при формировании документа договора.

Требование владельца: при формировании документа договора (contract,
contract_services, contract_goods_single и прочие формы из
CONTRACT_DOCUMENT_DOC_TYPES) необходимо требовать заполнения ключевых данных
договора (контрагент, предмет, позиции договора и ненулевая сумма/цена договора),
НЕ блокируя при этом служебные записки, ТЗ, авансовые отчёты и другие типы
документов.

Offline, синхронно, без БД/HTTP — на подставных объектах (SimpleNamespace),
по образцу test_contract_documents_use_contract_items.py / test_purchase_method_required.py.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.routers import documents as docs


def _mk_contract_item(name="Услуга", price=Decimal("1000"), qty=Decimal("1")):
    return SimpleNamespace(
        name=name,
        quantity=qty,
        unit="шт",
        unit_price=price,
        total=price * qty,
        product=None,
    )


def _mk_purchase(
    contractor_id=10,
    subject="Поставка оборудования",
    contract_items=None,
    contract_price=None,
    purchase_contract_type="single",
    parent_purchase_id=None,
    purchase_method="single",
):
    return SimpleNamespace(
        contractor_id=contractor_id,
        subject=subject,
        contract_items=contract_items if contract_items is not None else [_mk_contract_item()],
        contract_price=contract_price,
        purchase_contract_type=purchase_contract_type,
        parent_purchase_id=parent_purchase_id,
        purchase_method=purchase_method,
        items=[],
        total_nmck=None,
        nmck=None,
        planned_total_price=None,
    )


def test_contract_doc_without_contractor_raises_422():
    p = _mk_purchase(contractor_id=None)
    with pytest.raises(HTTPException) as exc_info:
        docs._require_contract_filled_for_doc(p, "contract_goods_single")
    assert exc_info.value.status_code == 422
    detail = exc_info.value.detail
    assert detail["code"] == "CONTRACT_FIELDS_REQUIRED"
    assert "contractor_id" in detail["missing_fields"]
    assert any(t["target"] == "contractor" for t in detail["missing_targets"])


def test_contract_doc_without_subject_raises_422():
    p = _mk_purchase(subject="   ")
    with pytest.raises(HTTPException) as exc_info:
        docs._require_contract_filled_for_doc(p, "contract_services")
    assert exc_info.value.status_code == 422
    detail = exc_info.value.detail
    assert detail["code"] == "CONTRACT_FIELDS_REQUIRED"
    assert "subject" in detail["missing_fields"]
    assert any(t["target"] == "subject" for t in detail["missing_targets"])


def test_contract_doc_with_zero_amount_raises_422():
    p = _mk_purchase(
        contract_items=[_mk_contract_item(price=Decimal("0"))],
        contract_price=Decimal("0"),
    )
    with pytest.raises(HTTPException) as exc_info:
        docs._require_contract_filled_for_doc(p, "contract")
    assert exc_info.value.status_code == 422
    detail = exc_info.value.detail
    assert detail["code"] == "CONTRACT_FIELDS_REQUIRED"
    assert "contract_price" in detail["missing_fields"]


def test_contract_doc_filled_passes():
    p = _mk_purchase()
    docs._require_contract_filled_for_doc(p, "contract_goods_single")
    docs._require_contract_filled_for_doc(p, "contract_services")
    docs._require_contract_filled_for_doc(p, "contract")


def test_framework_cumulative_head_without_price_passes_when_contractor_and_subject_filled():
    p = _mk_purchase(
        purchase_contract_type="framework_cumulative",
        parent_purchase_id=None,
        contract_items=[],
        contract_price=None,
    )
    docs._require_contract_filled_for_doc(p, "contract_services")


def test_framework_with_amount_head_without_price_raises_422():
    p = _mk_purchase(
        purchase_contract_type="framework_with_amount",
        parent_purchase_id=None,
        contract_items=[],
        contract_price=None,
    )
    with pytest.raises(HTTPException) as exc_info:
        docs._require_contract_filled_for_doc(p, "contract_services")
    assert exc_info.value.status_code == 422
    assert "contract_price" in exc_info.value.detail["missing_fields"]


def test_non_contract_docs_are_not_blocked():
    """Служебная записка, ТЗ, приказ, лист согласования и авансовый отчёт не блокируются."""
    p = _mk_purchase(
        contractor_id=None,
        subject="",
        contract_items=[],
        contract_price=None,
        purchase_method="advance",
    )
    for doc_type in (
        "service_note_procurement",
        "service_note_delivery",
        "service_note_payment",
        "service_note_advance",
        "tech_spec_request",
        "tech_spec_contract",
        "order_purchase",
        "approval_sheet",
        "fabrikant_contract_project",
    ):
        docs._require_contract_filled_for_doc(p, doc_type)
