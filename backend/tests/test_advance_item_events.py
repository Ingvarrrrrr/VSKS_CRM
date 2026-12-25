# -*- coding: utf-8 -*-
"""Unit-тесты для CL-50: event_id на PurchaseItem и группировка авансового отчёта по мероприятиям."""
from __future__ import annotations

import asyncio
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from app.models.purchase_item import PurchaseItem
from app.routers.purchase_items_edit import _ItemPatchBody
from app.schemas.purchases import PurchaseItemCreate, PurchaseItemOut
from app.services.documents.advance_amount import resolve_advance_items_total
from app.services.documents.advance_events_context import (
    NO_EVENT_LABEL,
    build_advance_events_context,
    resolve_advance_item_kind_label,
)
from app.services.documents.blank_placeholders import apply_blank_placeholders
from app.services.documents.contexts import (
    _build_contract_items_context,
    _build_items_list_from_purchase_items,
)
from app.services.documents.contexts_build import build_base_context_part1
from app.services.documents.stages_receipts import build_contract_items_and_receipts_context
from app.services.purchase_serializers import _item_to_out


def test_purchase_item_model_and_schema_have_event_id():
    """Модель PurchaseItem и схемы принимают/отдают event_id и event_name."""
    col = PurchaseItem.__table__.columns["event_id"]
    assert col.nullable is True
    assert col.index is True
    fks = list(col.foreign_keys)
    assert len(fks) == 1
    assert fks[0].target_fullname == "events.id"
    assert (fks[0].ondelete or "").upper() == "SET NULL"

    create_payload = PurchaseItemCreate(item_name="Бумага А4", event_id=42)
    assert create_payload.event_id == 42
    assert create_payload.model_dump()["event_id"] == 42

    out_payload = PurchaseItemOut(id=1, item_name="Бумага А4", event_id=42, event_name="Форум")
    assert out_payload.event_id == 42
    assert out_payload.event_name == "Форум"

    patch_clear = _ItemPatchBody(event_id=None)
    assert "event_id" in patch_clear.model_fields_set
    patch_omit = _ItemPatchBody(item_name="Новое имя")
    assert "event_id" not in patch_omit.model_fields_set


def test_item_serializer_outputs_event_id_and_event_name():
    """_item_to_out отдаёт event_id и event_name как через карту, так и через relationship."""
    item_ns = SimpleNamespace(
        id=10, wish_item_id=None, from_plan=False, product_id=None, product=None,
        item_name="Маркер", item_type="товар", quantity=Decimal("2"), unit="шт.",
        unit_price=Decimal("100.00"), total_price=Decimal("200.00"),
        final_unit_price=None, final_total=None, planned_quantity=None,
        planned_unit_price=None, planned_total=None, country_origin=None,
        contractor_id=None, contractor_inn=None, contractor_name=None, contractor=None,
        match_confirmed=True, receipt_id=None, vat_rate=None, vat_amount=None,
        total_with_vat=None, vat_on_top=None, feo_planned_item_id=None,
        feo_category_id=None, over_plan=False, needed_date=None,
        accepted_name=None, accepted_quantity=None, accepted_unit=None,
        tz_description=None, extra_attrs={}, item_form=None, split_column_key=None,
        event_id=7, event=SimpleNamespace(id=7, name="Слёт добровольцев"),
    )
    out_from_rel = _item_to_out(item_ns)
    assert out_from_rel.event_id == 7
    assert out_from_rel.event_name == "Слёт добровольцев"

    out_from_map = _item_to_out(item_ns, event_names={7: "Обновлённый слёт"})
    assert out_from_map.event_id == 7
    assert out_from_map.event_name == "Обновлённый слёт"


def test_advance_events_grouping_types_contractors_and_subtotals():
    """Группировка по 2 мероприятиям + «Без мероприятия» в конце, [Товар]/[Услуга],
    разбивка goods/services, полное наименование контрагента и совпадение итогов."""
    assert resolve_advance_item_kind_label(None) == "Товар"
    assert resolve_advance_item_kind_label("товар") == "Товар"
    assert resolve_advance_item_kind_label("Услуга") == "Услуга"
    assert resolve_advance_item_kind_label("работа") == "Услуга"

    ev_a = SimpleNamespace(id=10, name="Всероссийский форум «Территория»")
    ev_b = SimpleNamespace(id=20, name="Региональный слёт")
    ctr_a = SimpleNamespace(id=1, name="ООО «Комус»", full_name="Общество с ограниченной ответственностью «Комус»")
    ctr_b = SimpleNamespace(id=2, name="ИП Петров П.П.", full_name="")

    items = [
        SimpleNamespace(
            id=1, item_name="Вода питьевая", item_type=None,
            quantity=Decimal("10"), unit="шт.", unit_price=Decimal("50.00"), total_price=Decimal("500.00"),
            event_id=None, event=None, contractor_id=None, contractor=None,
            contractor_name="ООО «Аква-Сервис»", product=None,
        ),
        SimpleNamespace(
            id=2, item_name="Бумага офисная", item_type="товар",
            quantity=Decimal("5"), unit="уп.", unit_price=Decimal("400.00"), total_price=Decimal("2000.00"),
            event_id=10, event=ev_a, contractor_id=1, contractor=ctr_a, contractor_name=None, product=None,
        ),
        SimpleNamespace(
            id=3, item_name="Аренда проектора", item_type="услуга",
            quantity=Decimal("1"), unit="усл.", unit_price=Decimal("3500.00"), total_price=Decimal("3500.00"),
            event_id=20, event=ev_b, contractor_id=2, contractor=ctr_b, contractor_name=None, product=None,
        ),
        SimpleNamespace(
            id=4, item_name="Трансфер участников", item_type="услуга",
            quantity=Decimal("2"), unit="рейс", unit_price=Decimal("1250.00"), total_price=Decimal("2500.00"),
            event_id=10, event=ev_a, contractor_id=None, contractor=None,
            contractor_name="Индивидуальный предприниматель Сидоров С.С.", product=None,
        ),
    ]

    p = SimpleNamespace(id=99, purchase_method="advance", event_id=None, event=None, items=items)
    ctx = build_advance_events_context(p)
    groups = ctx["advance_event_groups"]
    assert len(groups) == 3

    assert groups[0]["event_name"] == "Всероссийский форум «Территория»"
    assert groups[0]["is_no_event"] is False
    assert groups[0]["items_count"] == 2
    assert groups[0]["subtotal_numeric"] == 4500.0
    assert groups[0]["subtotal"] == "4 500,00"
    assert len(groups[0]["goods"]) == 1
    assert groups[0]["goods"][0]["num"] == 1
    assert groups[0]["goods"][0]["name"] == "Бумага офисная"
    assert groups[0]["goods_subtotal"] == "2 000,00"
    assert "две тысячи" in groups[0]["goods_subtotal_words"]
    assert len(groups[0]["services"]) == 1
    assert groups[0]["services"][0]["num"] == 1
    assert groups[0]["services"][0]["name"] == "Трансфер участников"
    assert groups[0]["services_subtotal"] == "2 500,00"
    assert "две тысячи пятьсот" in groups[0]["services_subtotal_words"]

    assert groups[1]["event_name"] == "Региональный слёт"
    assert groups[1]["is_no_event"] is False
    assert groups[1]["items_count"] == 1
    assert groups[1]["subtotal_numeric"] == 3500.0
    assert groups[1]["subtotal"] == "3 500,00"
    assert groups[1]["goods"] == []
    assert groups[1]["goods_subtotal"] == "0,00"
    assert len(groups[1]["services"]) == 1
    assert groups[1]["services_subtotal"] == "3 500,00"

    assert groups[2]["event_name"] == NO_EVENT_LABEL
    assert groups[2]["is_no_event"] is True
    assert groups[2]["items_count"] == 1
    assert groups[2]["subtotal_numeric"] == 500.0
    assert groups[2]["subtotal"] == "500,00"
    assert len(groups[2]["goods"]) == 1
    assert groups[2]["goods_subtotal"] == "500,00"
    assert groups[2]["services"] == []
    assert groups[2]["services_subtotal"] == "0,00"

    assert groups[0]["items"][0]["type"] == "Товар"
    assert groups[0]["items"][0]["contractor_full_name"] == "Общество с ограниченной ответственностью «Комус»"
    assert groups[0]["items"][1]["type"] == "Услуга"
    assert groups[0]["items"][1]["contractor_full_name"] == "Индивидуальный предприниматель Сидоров С.С."
    assert groups[1]["items"][0]["type"] == "Услуга"
    assert groups[1]["items"][0]["contractor_full_name"] == "ИП Петров П.П."
    assert groups[2]["items"][0]["type"] == "Товар"
    assert groups[2]["items"][0]["contractor_full_name"] == "ООО «Аква-Сервис»"

    expected_total = resolve_advance_items_total(p)
    assert expected_total == 8500.0
    assert sum(g["subtotal_numeric"] for g in groups) == expected_total
    assert ctx["advance_items_total_numeric"] == expected_total
    assert ctx["advance_items_total"] == "8 500,00"

    text = ctx["advance_items_by_events_text"]
    assert "Мероприятие: Всероссийский форум «Территория»" in text
    assert "Мероприятие: Региональный слёт" in text
    assert NO_EVENT_LABEL in text
    assert text.index("Мероприятие: Всероссийский форум «Территория»") < text.index(NO_EVENT_LABEL)
    assert text.index("Мероприятие: Региональный слёт") < text.index(NO_EVENT_LABEL)
    assert "[Товар] Бумага офисная" in text
    assert "[Услуга] Трансфер участников" in text
    assert "Общество с ограниченной ответственностью «Комус»" in text
    assert "Итого по мероприятию «Всероссийский форум «Территория»»: 4 500,00 руб." in text
    assert "Итого по мероприятию «Региональный слёт»: 3 500,00 руб." in text
    assert "Общий итог: 8 500,00 руб." in text

    kind_text = ctx["advance_items_by_events_and_kind_text"]
    assert "Мероприятие: Всероссийский форум «Территория»" in kind_text
    assert "  Товары:\n    1. Бумага офисная" in kind_text
    assert "  Итого товары: 2 000,00 руб." in kind_text
    assert "  Услуги:\n    1. Трансфер участников" in kind_text
    assert "  Итого услуги: 2 500,00 руб." in kind_text
    assert "Итого по мероприятию «Всероссийский форум «Территория»»: 4 500,00 руб." in kind_text
    assert "Мероприятие: Региональный слёт" in kind_text
    assert "  Итого услуги: 3 500,00 руб." in kind_text
    assert NO_EVENT_LABEL in kind_text
    assert "Общий итог: 8 500,00 руб." in kind_text


def test_advance_context_fallback_to_purchase_event_and_db_batch_enrichment():
    """Фолбэк item.event_id or p.event_id + загрузка Event/Contractor в build_contract_items_and_receipts_context."""
    items = [
        SimpleNamespace(
            id=11, item_name="Флаг ВСКС", item_type="товар", quantity=Decimal("3"), unit="шт.",
            unit_price=Decimal("1000.00"), total_price=Decimal("3000.00"), event_id=None, contractor_id=55,
            contractor_name=None, vat_on_top=None, vat_rate=None, item_form=None, extra_attrs={}, product=None, tz_description=None,
        ),
        SimpleNamespace(
            id=12, item_name="Печать баннера", item_type="услуга", quantity=Decimal("1"), unit="усл.",
            unit_price=Decimal("2000.00"), total_price=Decimal("2000.00"), event_id=200, contractor_id=None,
            contractor_name="ООО «Принт Про»", vat_on_top=None, vat_rate=None, item_form=None, extra_attrs={}, product=None, tz_description=None,
        ),
    ]
    p = SimpleNamespace(
        id=501, purchase_number=501, registry_number="РЕЕ-2026-00501", purchase_method="advance",
        subject="Авансовый отчёт", status="draft", purchase_basis="single_supplier", purchase_contract_type="single",
        contract_number=None, contract_date=None, execution_term=None, execution_term_changed=None,
        delivery_date=None, country_origin=None, payment_doc_number=None, payment_doc_date=None,
        payment_amount=None, payment_federal=None, acceptance_docs=[], acceptance_doc_name=None,
        acceptance_doc_number=None, acceptance_doc_date=None, acceptance_doc_amount=None,
        contract_price=Decimal("5000.00"), planned_total_price=Decimal("5000.00"), total_nmck=Decimal("5000.00"),
        price_increase=None, feo_category=None, contractor=None, event_id=100, vat_mode="uniform",
        tz_vat_on_top=False, contract_vat_on_top=False, tz_duplicate_decisions=None,
        description_mode="exact", contract_form=None, items=items, contract_items=[],
    )

    items_list = _build_items_list_from_purchase_items(p)
    assert len(items_list) == 2
    assert items_list[0]["type"] == "Товар"
    assert items_list[1]["type"] == "Услуга"

    ctx = build_base_context_part1(
        p, None, None, None, "service_note_advance",
        "", "", "", "",
        "", "",
        items_list, "",
        {
            "items_sum_val": 5000.0,
            "doc_amount_val": 5000.0,
            "plan_amount_val": 5000.0,
            "contract_amount_val": 5000.0,
            "economy_val": None,
        },
    )

    # Mock db.execute: 1) ContractItem -> [], 2) Event -> [(100, ...), (200, ...)],
    # 3) Contractor -> [(55, full_name, name)], 4+) receipts/files -> []
    def _exec_side_effect(stmt, *args, **kwargs):
        sql_str = str(stmt)
        res = MagicMock()
        if "FROM contract_items" in sql_str:
            res.scalars.return_value.all.return_value = []
        elif "FROM events" in sql_str:
            res.all.return_value = [(100, "Мероприятие шапки"), (200, "Выставка")]
        elif "FROM contractors" in sql_str:
            res.all.return_value = [(55, "Общество с ограниченной ответственностью «Флагман»", "ООО «Флагман»")]
        else:
            res.scalars.return_value.all.return_value = []
            res.all.return_value = []
        return res

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=_exec_side_effect)
    tpl = MagicMock()
    tpl.get_xml.return_value = ""
    tpl.patch_xml.return_value = ""

    asyncio.run(build_contract_items_and_receipts_context(ctx, p, db, tpl, p.id, "service_note_advance"))

    assert len(ctx["advance_event_groups"]) == 2
    assert ctx["advance_event_groups"][0]["event_name"] == "Мероприятие шапки"
    assert ctx["advance_event_groups"][0]["subtotal"] == "3 000,00"
    assert ctx["advance_event_groups"][1]["event_name"] == "Выставка"
    assert ctx["advance_event_groups"][1]["subtotal"] == "2 000,00"

    # В items и contract_items проставились тип, event_name и полное имя контрагента
    assert ctx["items"][0]["type"] == "Товар"
    assert ctx["items"][0]["event_name"] == "Мероприятие шапки"
    assert ctx["items"][0]["contractor_full_name"] == "Общество с ограниченной ответственностью «Флагман»"
    assert ctx["items"][1]["type"] == "Услуга"
    assert ctx["items"][1]["event_name"] == "Выставка"
    assert ctx["items"][1]["contractor_full_name"] == "ООО «Принт Про»"

    assert ctx["contract_items"][0]["event_name"] == "Мероприятие шапки"
    assert ctx["contract_items"][0]["contractor_full_name"] == "Общество с ограниченной ответственностью «Флагман»"
    assert ctx["items_description"] == ctx["advance_items_by_events_text"]
    assert "Мероприятие: Мероприятие шапки" in ctx["advance_items_by_events_and_kind_text"]
    assert "Итого товары: 3 000,00 руб." in ctx["advance_items_by_events_and_kind_text"]
    assert "Итого услуги: 2 000,00 руб." in ctx["advance_items_by_events_and_kind_text"]
    assert "Мероприятие: Мероприятие шапки" in ctx["items_description"]
    assert "Общество с ограниченной ответственностью «Флагман»" in ctx["items_description"]

    # Проверка _build_contract_items_context напрямую (без stages_receipts)
    ci_ctx = asyncio.run(_build_contract_items_context(p, db))
    assert ci_ctx["contract_items"][0]["type"] == "Товар"
    assert ci_ctx["contract_items"][0]["event_name"] == "Мероприятие шапки"

    # blank_placeholders не подменяет пустые event_name/contractor_full_name на маркеры ошибки
    blanked = apply_blank_placeholders({
        "items_description": "",
        "advance_items_by_events_text": "",
        "advance_items_by_events_and_kind_text": "",
        "items": [{"num": 1, "name": "Позиция", "event_name": "", "contractor_full_name": ""}],
    })
    assert blanked["items_description"] == ""
    assert blanked["advance_items_by_events_text"] == ""
    assert blanked["advance_items_by_events_and_kind_text"] == ""
    assert blanked["items"][0]["event_name"] == ""
    assert blanked["items"][0]["contractor_full_name"] == ""


def test_service_note_advance_docx_renders_event_groups_types_and_full_contractors():
    """Реальный шаблон service_note_advance.docx выводит группы по мероприятиям, [Товар]/[Услуга] и полное имя контрагента."""
    import os
    from io import BytesIO
    import docx
    from docxtpl import DocxTemplate
    from app.services.documents.docx_normalization import _normalize_docx_bytes
    from app.services.documents.docx_post import _strip_word_comments, strip_template_legend

    tpl_path = os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "templates", "service_note_advance.docx")
    )
    with open(tpl_path, "rb") as f:
        norm_tpl, _ = _normalize_docx_bytes(f.read())

    p_with_events = SimpleNamespace(
        id=99,
        purchase_method="advance",
        event_id=None,
        event=None,
        items=[
            SimpleNamespace(
                id=1, item_name="Бумага офисная", item_type="товар",
                quantity=Decimal("5"), unit="уп.", unit_price=Decimal("400.00"), total_price=Decimal("2000.00"),
                event_id=10, event=SimpleNamespace(id=10, name="Всероссийский форум «Территория»"),
                contractor_id=1, contractor=SimpleNamespace(id=1, name="ООО «Комус»", full_name="Общество с ограниченной ответственностью «Комус»"),
                contractor_name=None, product=None,
            ),
            SimpleNamespace(
                id=2, item_name="Трансфер участников", item_type="услуга",
                quantity=Decimal("2"), unit="рейс", unit_price=Decimal("1250.00"), total_price=Decimal("2500.00"),
                event_id=None, event=None,
                contractor_id=None, contractor=None,
                contractor_name="Индивидуальный предприниматель Сидоров С.С.", product=None,
            ),
        ],
    )
    adv_ctx = build_advance_events_context(p_with_events)
    ctx = {
        "customer_short_name": "АНО «ВСКС»",
        "customer_signatory_name_genitive": "Козееву Е.В.",
        "initiator_role": "Руководитель",
        "initiator_name": "Иванов И.И.",
        "doc_kind": "advance",
        "today": "23.12.2026",
        "subject": "Расходы на форум",
        "contract_price_num": "4 500,00",
        "contract_price_words": "четыре тысячи пятьсот рублей 00 копеек",
        "responsible_person": "Петров П.П.",
        "service_deadline_date": "31.12.2026",
        "feo_path": "Мероприятия",
        "subsidy_name": "ФАДМ 2026",
        "contractors_list": "ООО «Комус», Индивидуальный предприниматель Сидоров С.С.",
        "receipts_table": "",
        "receipts_list": "",
        "items": [],
        **adv_ctx,
    }
    tpl = DocxTemplate(BytesIO(norm_tpl))
    from app.services.documents.blank_placeholders import render_docx
    render_docx(tpl, ctx)
    buf = BytesIO()
    tpl.save(buf)
    raw = strip_template_legend(_strip_word_comments(buf.getvalue()))
    doc = docx.Document(BytesIO(raw))
    full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())

    assert "Мероприятие: Всероссийский форум «Территория»" in full_text
    assert "[Товар] Бумага офисная" in full_text
    assert "Общество с ограниченной ответственностью «Комус»" in full_text
    assert "Итого по мероприятию «Всероссийский форум «Территория»»: 2 000,00 руб." in full_text
    assert "Без мероприятия" in full_text
    assert "[Услуга] Трансфер участников" in full_text
    assert "Индивидуальный предприниматель Сидоров С.С." in full_text
    assert "Итого (Без мероприятия): 2 500,00 руб." in full_text

    # Без мероприятий: аккуратный список с типом и контрагентом, без заголовка «Мероприятие:»/«Без мероприятия»
    p_no_events = SimpleNamespace(
        id=100,
        purchase_method="advance",
        event_id=None,
        event=None,
        items=[
            SimpleNamespace(
                id=3, item_name="Ноутбук", item_type="товар",
                quantity=Decimal("1"), unit="шт.", unit_price=Decimal("50000.00"), total_price=Decimal("50000.00"),
                event_id=None, event=None,
                contractor_id=1, contractor=SimpleNamespace(id=1, name="ООО «Озон»", full_name="Общество с ограниченной ответственностью «Интернет Решения»"),
                contractor_name=None, product=None,
            ),
        ],
    )
    adv_no_ev = build_advance_events_context(p_no_events)
    ctx_no_ev = {**ctx, **adv_no_ev}
    tpl2 = DocxTemplate(BytesIO(norm_tpl))
    render_docx(tpl2, ctx_no_ev)
    buf2 = BytesIO()
    tpl2.save(buf2)
    raw2 = strip_template_legend(_strip_word_comments(buf2.getvalue()))
    doc2 = docx.Document(BytesIO(raw2))
    text_no_ev = "\n".join(p.text for p in doc2.paragraphs if p.text.strip())

    assert "[Товар] Ноутбук" in text_no_ev
    assert "Общество с ограниченной ответственностью «Интернет Решения»" in text_no_ev
    assert "Мероприятие:" not in text_no_ev
    assert "Без мероприятия" not in text_no_ev


def test_advance_events_by_kind_no_events_and_template_metadata():
    """Все позиции без мероприятия -> Товары/Услуги без заголовка мероприятия + наличие в TEMPLATE_VARIABLES и demo."""
    from app.services.documents.template_preview_demo import build_demo_context
    from app.services.documents.template_variables import TEMPLATE_VARIABLES

    p = SimpleNamespace(
        id=101, purchase_method="advance", event_id=None, event=None,
        items=[
            SimpleNamespace(id=1, item_name="Маркер", item_type="товар", quantity=Decimal("2"), unit="шт.",
                            unit_price=Decimal("100.00"), total_price=Decimal("200.00"),
                            event_id=None, event=None, contractor_id=None, contractor=None, contractor_name="ООО «А»", product=None),
            SimpleNamespace(id=2, item_name="Доставка", item_type="услуга", quantity=Decimal("1"), unit="усл.",
                            unit_price=Decimal("300.00"), total_price=Decimal("300.00"),
                            event_id=None, event=None, contractor_id=None, contractor=None, contractor_name="ООО «Б»", product=None),
        ],
    )
    adv = build_advance_events_context(p)
    txt = adv["advance_items_by_events_and_kind_text"]
    assert txt.startswith("Товары:\n  1. Маркер")
    assert "Итого товары: 200,00 руб." in txt
    assert "Услуги:\n  1. Доставка" in txt
    assert "Итого услуги: 300,00 руб." in txt
    assert "Итого по мероприятию" not in txt
    assert "Общий итог: 500,00 руб." in txt

    non_adv = build_advance_events_context(SimpleNamespace(id=102, purchase_method="single", items=[]))
    assert non_adv["advance_items_by_events_and_kind_text"] == ""

    vars_map = {v: desc for (v, desc, _, _) in TEMPLATE_VARIABLES if v}
    assert "{{advance_items_by_events_and_kind_text}}" in vars_map
    grp_desc = vars_map["{% for g in advance_event_groups %} ... {% endfor %}"]
    for key in ("g.goods", "g.goods_subtotal", "g.services", "g.services_subtotal"):
        assert key in grp_desc

    demo_adv = build_demo_context("service_note_advance")
    assert demo_adv["advance_items_by_events_and_kind_text"]
    assert demo_adv["advance_event_groups"][0]["goods"] and demo_adv["advance_event_groups"][0]["services"]
    assert build_demo_context("service_note_delivery")["advance_items_by_events_and_kind_text"] == ""
