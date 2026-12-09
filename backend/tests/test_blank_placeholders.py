# -*- coding: utf-8 -*-
"""Тест модуля app/services/documents/blank_placeholders.py (ПРАВИЛО №6).

Владелец (28.10.2026): если дата/номер в шаблоне есть, а в данных пусто —
печатать линию подчёркивания ("__.__.____" для даты, 21 "_" для номера),
чтобы вписать от руки после распечатки, а не "" (пустое место без ориентира,
где писать) и не падать на отсутствующем значении.

Три уровня проверки:
1. Blank — печатается линией, но ложен в Python/Jinja (bool/len/==).
2. apply_blank_placeholders — какие ключи гасятся, какие нет (денежные/
   служебные/today, item.num, вложенные items/items_list).
3. Сквозной рендер маленького docx-шаблона (собран здесь же через
   python-docx) через реальный docxtpl — пустые значения печатаются линией,
   {% if %}/{% else %} работает как и раньше с "".

Плюс статическая проверка: все найденные ранее места рендера документов
зовут render_docx(), а не tpl.render()/doc.render() напрямую — одна точка
применения гашения (ПРАВИЛО №6), не вторая копия логики по месту рендера.
"""
import os
import re
import sys
from io import BytesIO

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from docx import Document
from docxtpl import DocxTemplate

from app.services.documents.blank_placeholders import (
    Blank,
    BLANK_DATE,
    BLANK_NUMBER,
    BLANK_DAY,
    BLANK_MONTH,
    BLANK_YEAR,
    MISSING_COLOR_HEX,
    MISSING_CONTRACTOR_TEXT,
    MISSING_PURCHASE_TEXT,
    MISSING_SHADING_FILL,
    apply_blank_placeholders,
    render_docx,
)
from app.services.documents.filled_highlight import FILL_END, FILL_START


# ── 1. Blank ──────────────────────────────────────────────────────────────

def test_blank_prints_as_line_but_falsy():
    b = Blank(MISSING_PURCHASE_TEXT)
    assert str(b) == MISSING_PURCHASE_TEXT
    assert bool(b) is False
    assert len(b) == 0
    assert (b == "") is True
    assert (b == None) is True  # noqa: E711 — проверяем именно __eq__, не `is`
    assert not b  # as in `if not value`


def test_blank_in_if_condition_takes_else_branch():
    b = Blank(MISSING_PURCHASE_TEXT)
    if b:
        taken = "then"
    else:
        taken = "else"
    assert taken == "else"


# ── 2. apply_blank_placeholders — выбор ключей ──────────────────────────────

def test_empty_purchase_fields_get_purchase_placeholder():
    out = apply_blank_placeholders({"delivery_date": None, "contract_end_date": "", "subject": ""})
    assert str(out["delivery_date"]) == MISSING_PURCHASE_TEXT
    assert str(out["contract_end_date"]) == MISSING_PURCHASE_TEXT
    assert str(out["subject"]) == MISSING_PURCHASE_TEXT
    assert not out["delivery_date"]
    assert not out["contract_end_date"]


def test_empty_contractor_fields_get_contractor_placeholder():
    out = apply_blank_placeholders({
        "contractor_address": None,
        "contractor_bank_name": "",
        "contractor_signatory_name": "   ",
        "contractor_org_type": "",
    })
    assert str(out["contractor_address"]) == MISSING_CONTRACTOR_TEXT
    assert str(out["contractor_bank_name"]) == MISSING_CONTRACTOR_TEXT
    assert str(out["contractor_signatory_name"]) == MISSING_CONTRACTOR_TEXT
    assert not out["contractor_address"]
    # contractor_org_type — служебный enum для {% if contractor_org_type == 'ИП' %}, не печатается напрямую
    assert out["contractor_org_type"] == ""


def test_filled_date_field_not_touched():
    out = apply_blank_placeholders({"delivery_date": "20.01.2026"})
    assert out["delivery_date"] == "20.01.2026"
    assert not isinstance(out["delivery_date"], Blank)


def test_empty_number_field_blanked():
    out = apply_blank_placeholders({
        "procurement_order_number": "",
        "contract_number": None,
        "registry_number": "   ",
    })
    assert str(out["procurement_order_number"]) == MISSING_PURCHASE_TEXT
    assert str(out["contract_number"]) == MISSING_PURCHASE_TEXT
    assert str(out["registry_number"]) == MISSING_PURCHASE_TEXT


def test_contract_date_parts_use_purchase_placeholder():
    out = apply_blank_placeholders({
        "contract_date_day": "",
        "contract_date_month": None,
        "contract_date_year": "",
    })
    assert str(out["contract_date_day"]) == MISSING_PURCHASE_TEXT
    assert str(out["contract_date_month"]) == MISSING_PURCHASE_TEXT
    assert str(out["contract_date_year"]) == MISSING_PURCHASE_TEXT


def test_today_never_blanked():
    out = apply_blank_placeholders({"today": "", "today_iso": ""})
    assert out["today"] == ""
    assert out["today_iso"] == ""


def test_item_num_field_excluded_but_item_dates_numbers_blanked():
    out = apply_blank_placeholders({
        "items": [
            {"num": "", "name": "Товар", "item_number": "", "delivery_date": ""},
        ],
    })
    item = out["items"][0]
    assert item["num"] == ""  # «кроме item 'num'»
    assert str(item["item_number"]) == MISSING_PURCHASE_TEXT
    assert str(item["delivery_date"]) == MISSING_PURCHASE_TEXT


def test_items_list_alias_also_processed():
    out = apply_blank_placeholders({
        "items_list": [{"delivery_date": None}],
    })
    assert str(out["items_list"][0]["delivery_date"]) == MISSING_PURCHASE_TEXT


def test_context_not_mutated():
    ctx = {"delivery_date": None, "items": [{"delivery_date": None}]}
    apply_blank_placeholders(ctx)
    assert ctx["delivery_date"] is None
    assert ctx["items"][0]["delivery_date"] is None


# ── 3. Сквозной рендер через docxtpl + жёлтое выделение ─────────────────────

def _build_minimal_template() -> BytesIO:
    doc = Document()
    doc.add_paragraph("Дата поставки: {{ delivery_date }}")
    doc.add_paragraph("Адрес подрядчика: {{ contractor_address }}")
    doc.add_paragraph(
        "Договор действует до {% if contract_end_date %}{{ contract_end_date }}"
        "{% else %}полного исполнения обязательств{% endif %}"
    )
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


def _all_text(tpl: DocxTemplate) -> str:
    return "\n".join(p.text for p in tpl.docx.paragraphs)


def test_render_docx_blanks_empty_fields_and_highlights_red_pink_and_keeps_if_else():
    from docx.oxml.ns import qn
    tpl = DocxTemplate(_build_minimal_template())
    render_docx(tpl, {
        "delivery_date": None,
        "contractor_address": "",
        "contract_end_date": "",
    })
    text = _all_text(tpl)
    assert f"Дата поставки: {MISSING_PURCHASE_TEXT}" in text
    assert f"Адрес подрядчика: {MISSING_CONTRACTOR_TEXT}" in text
    assert "до полного исполнения обязательств" in text

    # Незаполненные маркеры выделяются красным текстом (#CC0000) и розовой заливкой
    # (#FFE4E6), БЕЗ жёлтого w:highlight — жёлтый фон только для автозаполненных.
    missing_styled_texts = []
    yellow_texts = []
    plain_texts = []
    for p in tpl.docx.paragraphs:
        for r in p._p.findall(qn("w:r")):
            t_text = "".join((t.text or "") for t in r.findall(qn("w:t")))
            rPr = r.find(qn("w:rPr"))
            hl = rPr.find(qn("w:highlight")) if rPr is not None else None
            color = rPr.find(qn("w:color")) if rPr is not None else None
            shd = rPr.find(qn("w:shd")) if rPr is not None else None
            if hl is not None and hl.get(qn("w:val")) == "yellow":
                yellow_texts.append(t_text)
            elif (
                color is not None and color.get(qn("w:val")) == MISSING_COLOR_HEX
                and shd is not None and shd.get(qn("w:fill")) == MISSING_SHADING_FILL
            ):
                missing_styled_texts.append(t_text)
            else:
                plain_texts.append(t_text)
            assert FILL_START not in t_text and FILL_END not in t_text

    assert MISSING_PURCHASE_TEXT in missing_styled_texts
    assert MISSING_CONTRACTOR_TEXT in missing_styled_texts
    assert MISSING_PURCHASE_TEXT not in yellow_texts
    assert MISSING_CONTRACTOR_TEXT not in yellow_texts
    assert any("Дата поставки:" in t for t in plain_texts)
    assert any("полного исполнения" in t for t in plain_texts)


def test_render_docx_keeps_filled_values_and_highlights_yellow():
    from docx.oxml.ns import qn
    tpl = DocxTemplate(_build_minimal_template())
    render_docx(tpl, {
        "delivery_date": "20.01.2026",
        "contractor_address": "г. Москва, ул. Примерная, д. 1",
        "contract_end_date": "31.12.2026",
    })
    text = _all_text(tpl)
    assert "Дата поставки: 20.01.2026" in text
    assert "Адрес подрядчика: г. Москва, ул. Примерная, д. 1" in text
    assert "до 31.12.2026" in text
    assert "полного исполнения" not in text

    yellow_texts = []
    plain_texts = []
    for p in tpl.docx.paragraphs:
        for r in p._p.findall(qn("w:r")):
            t_text = "".join((t.text or "") for t in r.findall(qn("w:t")))
            rPr = r.find(qn("w:rPr"))
            hl = rPr.find(qn("w:highlight")) if rPr is not None else None
            if hl is not None and hl.get(qn("w:val")) == "yellow":
                yellow_texts.append(t_text)
            else:
                plain_texts.append(t_text)
            assert FILL_START not in t_text and FILL_END not in t_text

    assert "20.01.2026" in yellow_texts
    assert "г. Москва, ул. Примерная, д. 1" in yellow_texts
    assert "31.12.2026" in yellow_texts
    assert any("Дата поставки:" in t for t in plain_texts)
    assert not any("Дата поставки:" in t for t in yellow_texts)


def test_render_docx_multiline_header_existing_highlight_and_disable_flag():
    from docx.oxml.ns import qn
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Договор № {{ num }}"
    p = doc.add_paragraph("Позиция: {{ item_desc }}")
    # Проверяем, что существующий highlight в rPr не дублируется, а заменяется
    p.runs[0].font.highlight_color = 3  # WD_COLOR_INDEX.TURQUOISE
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)

    tpl = DocxTemplate(buf)
    render_docx(tpl, {
        "num": "Д-123 & <А>",
        "item_desc": "Строка 1 <X>\nСтрока 2 & Y",
    })
    out = BytesIO()
    tpl.save(out)
    raw = out.getvalue()
    assert FILL_START.encode("utf-8") not in raw
    assert FILL_END.encode("utf-8") not in raw

    rendered = Document(BytesIO(raw))
    # Проверяем абзац с переносом строки и существующим highlight
    hl_runs = []
    for r in rendered.paragraphs[0]._p.findall(qn("w:r")):
        rPr = r.find(qn("w:rPr"))
        hls = rPr.findall(qn("w:highlight")) if rPr is not None else []
        assert len(hls) <= 1, "Не должно быть дублей <w:highlight> в <w:rPr>"
        if hls and hls[0].get(qn("w:val")) == "yellow":
            hl_runs.append("".join(t.text or "" for t in r.findall(qn("w:t"))))
    assert any("Строка 1 <X>" in txt and "Строка 2 & Y" in txt for txt in hl_runs)

    # Проверяем header
    hdr_hl = []
    for r in rendered.sections[0].header.paragraphs[0]._p.findall(qn("w:r")):
        rPr = r.find(qn("w:rPr"))
        hl = rPr.find(qn("w:highlight")) if rPr is not None else None
        if hl is not None and hl.get(qn("w:val")) == "yellow":
            hdr_hl.append("".join(t.text or "" for t in r.findall(qn("w:t"))))
    assert "Д-123 & <А>" in hdr_hl

    # Проверка отключения через highlight_filled=False
    buf.seek(0)
    tpl_off = DocxTemplate(buf)
    render_docx(tpl_off, {"num": "Д-1", "item_desc": "Текст"}, highlight_filled=False)
    for r in tpl_off.docx.paragraphs[0]._p.findall(qn("w:r")):
        rPr = r.find(qn("w:rPr"))
        hl = rPr.find(qn("w:highlight")) if rPr is not None else None
        if hl is not None:
            assert hl.get(qn("w:val")) != "yellow"


# ── 4. Все точки рендера зовут render_docx, не tpl.render() напрямую ───────

_BACKEND_APP = os.path.join(os.path.dirname(__file__), "..", "app")

# Файлы, где .render( на DocxTemplate — НЕ печать реального документа:
# - subsidy_templates.py / docx_normalization.py: tpl.render({}) — пробный
#   рендер шаблона, проверка что шаблон не падает (пустой context, гасить нечего);
# - smoke_and_seeds.py: стартовый smoke-тест на фиктивных данных, не выдаётся
#   пользователю.
_ALLOWED_DIRECT_RENDER = {
    os.path.normpath(os.path.join(_BACKEND_APP, "routers", "subsidy_templates.py")),
    os.path.normpath(os.path.join(_BACKEND_APP, "services", "documents", "docx_normalization.py")),
    os.path.normpath(os.path.join(_BACKEND_APP, "startup", "smoke_and_seeds.py")),
    os.path.normpath(os.path.join(_BACKEND_APP, "services", "documents", "blank_placeholders.py")),
}

_RENDER_CALL_RE = re.compile(r"\b(\w+)\.render\(")

# Положительная проверка: конкретные файлы, где раньше жил прямой
# tpl.render(context)/doc.render(context) на реальном документе — теперь
# должны импортировать render_docx (иначе предыдущая регрессионная проверка
# была бы бессмысленна — ничего не находит, потому что ничего не искала).
_KNOWN_CONVERTED_FILES = (
    os.path.join(_BACKEND_APP, "services", "documents", "stages_render.py"),
    os.path.join(_BACKEND_APP, "services", "documents", "stages_merge.py"),
    os.path.join(_BACKEND_APP, "services", "documents", "fabrikant_package.py"),
    os.path.join(_BACKEND_APP, "routers", "wish_documents.py"),
    os.path.join(_BACKEND_APP, "routers", "trips_waybill.py"),
    os.path.join(_BACKEND_APP, "services", "waybill_docx.py"),
    os.path.join(_BACKEND_APP, "services", "plan_graph_export_docx.py"),
)


@pytest.mark.parametrize("fpath", _KNOWN_CONVERTED_FILES)
def test_known_render_point_imports_render_docx(fpath):
    with open(fpath, encoding="utf-8") as fh:
        src = fh.read()
    assert "render_docx" in src, f"{fpath} должен использовать render_docx()"
    assert ".render(context)" not in src and ".render(ctx)" not in src


def test_all_known_render_points_use_render_docx():
    """Регрессионный guard: любой БУДУЩИЙ `tpl.render(context)`/`doc.render(...)`
    на объекте docxtpl, добавленный мимо render_docx(), должен провалить этот
    тест. Сейчас таких мест не осталось (все переведены на render_docx) —
    цикл просто ничего не найдёт, это ожидаемо и является признаком успеха,
    а не поводом считать проверку нерабочей."""
    for dirpath, _dirs, files in os.walk(_BACKEND_APP):
        for fname in files:
            if not fname.endswith(".py"):
                continue
            fpath = os.path.normpath(os.path.join(dirpath, fname))
            if fpath in _ALLOWED_DIRECT_RENDER:
                continue
            with open(fpath, encoding="utf-8") as fh:
                src = fh.read()
            for lineno, line in enumerate(src.splitlines(), start=1):
                m = _RENDER_CALL_RE.search(line)
                if not m:
                    continue
                var = m.group(1)
                if var in ("render_docx", "self", "cls"):
                    continue
                # Эвристика: интересуют только вызовы .render( на объекте,
                # похожем на DocxTemplate/Document (tpl/doc/sec_tpl/...),
                # не произвольные .render() других классов проекта.
                if not re.search(r"(tpl|doc)\w*\.render\(", line, re.IGNORECASE):
                    continue
                assert "render_docx(" in line or "def render_docx" in src, (
                    f"{fpath}:{lineno} зовёт .render() напрямую, минуя "
                    f"render_docx() — строка: {line.strip()!r}"
                )
