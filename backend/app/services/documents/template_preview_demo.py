"""Демо-контекст и демонстрационный чек PNG для живого предпросмотра шаблонов."""
from __future__ import annotations

import tempfile
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from docx.shared import Cm as _Cm
from docxtpl import DocxTemplate, InlineImage

from app.services.documents.doc_types import RECEIPTS_LIST_MARKER, RECEIPTS_TABLE_MARKER
from app.services.documents.template_variables import TEMPLATE_VARIABLES

_BOOL_VAR_NAMES = frozenset({
    "vat_applicable",
    "amount_is_planned",
    "third_party_involved",
    "is_prepayment",
    "is_retroactive",
    "delivery_by_supplier",
    "has_stages",
})


def _build_demo_receipt_png_bytes() -> bytes:
    """Генерирует демонстрационный чек PNG через единый _render_receipt_png."""
    from app.services.receipts_render import _render_receipt_png

    demo_receipt = SimpleNamespace(
        raw_json={
            "operationType": 1,
            "requestNumber": 14,
            "shiftNumber": 7,
            "items": [
                {
                    "name": "Канцелярские принадлежности",
                    "price": 150000,
                    "quantity": 2,
                    "sum": 300000,
                    "nds": 1,
                    "ndsSum": 50000,
                }
            ],
        },
        total_sum=3000.00,
        ecash_sum=3000.00,
        cash_sum=0.0,
        prepaid_sum=0.0,
        nds_sum=500.00,
        taxation_type=1,
        kkt_reg_id="0001234567001234",
        fiscal_drive_number="7281440500123456",
        fiscal_document_number=412,
        fiscal_sign="2948103451",
        seller_name="ООО «Интернет Решения»",
        seller_inn="7704217370",
        retail_place="г. Москва, Пресненская наб., д. 10",
        retail_place_address="123112, г. Москва",
        receipt_datetime=datetime(2026, 5, 13, 14, 25),
        operator="Иванова М.С.",
        operator_inn="",
    )
    return _render_receipt_png(demo_receipt)


def build_demo_context(doc_type: str) -> dict[str, Any]:
    """Собирает демо-контекст из TEMPLATE_VARIABLES + 2 позиции + маркеры чеков."""
    ctx: dict[str, Any] = {}
    for var_expr, _desc, _ex_tpl, ex_res in TEMPLATE_VARIABLES:
        if not var_expr or not var_expr.startswith("{{") or not var_expr.endswith("}}"):
            continue
        inner = var_expr[2:-2].strip()
        if not inner or "." in inner or " " in inner:
            continue
        ctx[inner] = (str(ex_res).strip().lower() == "true") if inner in _BOOL_VAR_NAMES else ex_res

    ctx["doc_kind"] = (
        doc_type[len("service_note_"):]
        if doc_type and doc_type.startswith("service_note_")
        else ""
    )
    ctx["contractor_name"] = ctx.get("contractor_short_name") or "ООО «Ромашка»"
    ctx.setdefault("item_categories", "Услуги связи")
    ctx.setdefault("order_number", ctx.get("procurement_order_number", "17"))
    ctx.setdefault("nmcd_undetermined", False)
    ctx.setdefault("is_advance_report", doc_type == "service_note_advance")

    demo_items = [
        {
            "num": 1,
            "name": "Услуги мобильной связи",
            "description": "Корпоративная SIM-карта, тариф «Бизнес»",
            "type": "Услуга" if doc_type == "service_note_advance" else "услуга",
            "item_kind": "Услуга" if doc_type == "service_note_advance" else "услуга",
            "event_name": "Всероссийский слёт",
            "contractor_name": "ООО «Интернет Решения»",
            "contractor_full_name": "Общество с ограниченной ответственностью «Интернет Решения»",
            "quantity": "10",
            "unit": "шт.",
            "unit_price": "10 000,00",
            "total_price": "100 000,00",
            "vat_rate": "20%",
            "vat_amount": "16 666,67",
            "photo": "",
            "form_summary": "",
            "menu_lines": [],
            "extra": {},
        },
        {
            "num": 2,
            "name": "Доступ к сети Интернет",
            "description": "Выделенный канал связи 100 Мбит/с",
            "type": "Услуга" if doc_type == "service_note_advance" else "услуга",
            "item_kind": "Услуга" if doc_type == "service_note_advance" else "услуга",
            "event_name": "Всероссийский слёт",
            "contractor_name": "ИП Иванов И.И.",
            "contractor_full_name": "Индивидуальный предприниматель Иванов Иван Иванович",
            "quantity": "1",
            "unit": "усл.",
            "unit_price": "30 000,00",
            "total_price": "30 000,00",
            "vat_rate": "20%",
            "vat_amount": "5 000,00",
            "photo": "",
            "form_summary": "",
            "menu_lines": [],
            "extra": {},
        },
    ]
    ctx["items"] = demo_items
    ctx["items_list"] = demo_items
    ctx["contract_items"] = demo_items
    ctx["items_count"] = len(demo_items)

    ctx["approvers"] = [
        {
            "num": 1,
            "role_name": "Начальник отдела",
            "full_name": "Петров П.П.",
            "full_name_full": "Петров Пётр Петрович",
            "signature_img": "",
            "decided_date": "12.05.2026",
            "note": "Согласовано",
            "full_name_gen": "Петрова Петра Петровича",
            "role_name_gen": "начальника отдела",
        },
        {
            "num": 2,
            "role_name": "Главный бухгалтер",
            "full_name": "Петрова И.С.",
            "full_name_full": "Петрова Ирина Сергеевна",
            "signature_img": "",
            "decided_date": "12.05.2026",
            "note": "Лимиты подтверждены",
            "full_name_gen": "Петровой Ирины Сергеевны",
            "role_name_gen": "главного бухгалтера",
        },
    ]
    ctx["commission_members"] = [
        {"name": "Иванов И.И.", "role": "Председатель комиссии"},
        {"name": "Петров П.П.", "role": "Член комиссии"},
        {"name": "Сидоров С.С.", "role": "Секретарь комиссии"},
    ]
    ctx["stages"] = []

    if doc_type == "service_note_advance":
        ctx["receipts_table"] = RECEIPTS_TABLE_MARKER
        ctx["receipts_list"] = RECEIPTS_LIST_MARKER
        ctx.setdefault("contractors_list", "ООО «Интернет Решения», ИП Иванов И.И.")
        demo_goods = [
            {
                **demo_items[1],
                "num": 1,
                "name": "Оборудование для мероприятия",
                "description": "Проектор и экран",
                "type": "Товар",
                "item_kind": "Товар",
                "unit": "компл.",
            }
        ]
        demo_services = [{**demo_items[0], "num": 1}]
        ctx["advance_event_groups"] = [
            {
                "num": 1,
                "event_id": 1,
                "event_name": "Всероссийский слёт",
                "is_no_event": False,
                "items": [demo_services[0], {**demo_goods[0], "num": 2}],
                "items_count": 2,
                "subtotal": "130 000,00",
                "subtotal_numeric": 130000.0,
                "subtotal_words": "сто тридцать тысяч рублей 00 копеек",
                "goods": demo_goods,
                "goods_subtotal": "30 000,00",
                "goods_subtotal_words": "тридцать тысяч рублей 00 копеек",
                "services": demo_services,
                "services_subtotal": "100 000,00",
                "services_subtotal_words": "сто тысяч рублей 00 копеек",
            }
        ]
        ctx["advance_items_by_events_text"] = (
            "Мероприятие: Всероссийский слёт\n"
            "  1. [Услуга] Услуги мобильной связи — 10 шт. × 10 000,00 руб. = 100 000,00 руб. "
            "(Контрагент: Общество с ограниченной ответственностью «Интернет Решения»)\n"
            "  2. [Товар] Оборудование для мероприятия — 1 компл. × 30 000,00 руб. = 30 000,00 руб. "
            "(Контрагент: Индивидуальный предприниматель Иванов Иван Иванович)\n"
            "  Итого по мероприятию «Всероссийский слёт»: 130 000,00 руб.\n\n"
            "Общий итог: 130 000,00 руб."
        )
        ctx["advance_items_by_events_and_kind_text"] = (
            "Мероприятие: Всероссийский слёт\n"
            "  Товары:\n"
            "    1. Оборудование для мероприятия — 1 компл. × 30 000,00 руб. = 30 000,00 руб. "
            "(Контрагент: Индивидуальный предприниматель Иванов Иван Иванович)\n"
            "  Итого товары: 30 000,00 руб.\n"
            "  Услуги:\n"
            "    1. Услуги мобильной связи — 10 шт. × 10 000,00 руб. = 100 000,00 руб. "
            "(Контрагент: Общество с ограниченной ответственностью «Интернет Решения»)\n"
            "  Итого услуги: 100 000,00 руб.\n"
            "  Итого по мероприятию «Всероссийский слёт»: 130 000,00 руб.\n\n"
            "Общий итог: 130 000,00 руб."
        )
        ctx["items_description"] = ctx["advance_items_by_events_text"]
    else:
        ctx["receipts_table"] = ""
        ctx["receipts_list"] = ""
        ctx["advance_event_groups"] = []
        ctx["advance_items_by_events_text"] = ""
        ctx["advance_items_by_events_and_kind_text"] = ""
        ctx.setdefault("items_description", "")

    for key in ("receipts", "receipt_images", "receipts_small", "receipts_full", "receipt_pairs", "left_receipts", "right_receipts"):
        ctx[key] = []

    return ctx


def attach_demo_receipt_png(context: dict, tpl: DocxTemplate) -> list[str]:
    """Создаёт временный PNG-файл демо-чека и заполняет InlineImage-списки в context."""
    png_bytes = _build_demo_receipt_png_bytes()
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    try:
        tmp.write(png_bytes)
    finally:
        tmp.close()

    png_path = tmp.name
    img_def = [InlineImage(tpl, png_path, width=_Cm(6.5))]
    img_small = [InlineImage(tpl, png_path, width=_Cm(4.5))]
    img_full = [InlineImage(tpl, png_path, width=_Cm(14.0))]
    context["receipts"] = img_def
    context["receipt_images"] = img_def
    context["receipts_small"] = img_small
    context["receipts_full"] = img_full
    context["receipt_pairs"] = [{"left": img_small[0], "right": None}]
    context["left_receipts"] = list(img_small)
    context["right_receipts"] = list(img_small)
    context["receipts_table"] = RECEIPTS_TABLE_MARKER
    context["receipts_list"] = RECEIPTS_LIST_MARKER
    return [png_path]
