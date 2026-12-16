# -*- coding: utf-8 -*-
"""Регрессионный тест генерации .docx служебной записки на аванс (service_note_advance).

Проверяет корневую причину отказа Microsoft Word при открытии файла:
  1. Неэкранированные `<`, `>`, `&` и управляющие символы в пользовательских
     данных (subject, item.name, contractor_name, feo_path и др.) при рендере
     через `docxtpl` с `autoescape=False` ломали XML-дерево (`<w:p>` / `<w:sectPr>`
     внутри `<w:p>` при парсинге lxml `recover=True`), из-за чего Word выдавал
     «Ошибка Word при попытке открытия файла. Проверьте разрешения...».
  2. Проверка валидности ZIP-архива (без битых CRC и дубликатов имён),
     валидности каждого `.xml`/`.rels` внутри `.docx`, отсутствия вложенных
     `<w:p>` / невалидных `CommentReference`, а также парсинга через `python-docx`.
  3. Проверка `finalize_response` и `build_safe_docx_filename`: безопасное имя
     файла в `Content-Disposition` (ограниченная длина <= 100 символов с `.docx`
     на конце, без запрещённых символов Windows, `latin-1`-безопасный заголовок).
"""
import os
import sys
import tempfile
import zipfile
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import unquote

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import docx
from docx.shared import Cm
from docxtpl import DocxTemplate, InlineImage
from lxml import etree
from PIL import Image

from app.services.documents.blank_placeholders import render_docx
from app.services.documents.doc_types import RECEIPTS_LIST_MARKER, RECEIPTS_TABLE_MARKER
from app.services.documents.docx_normalization import _normalize_docx_bytes
from app.services.documents.docx_post import _strip_word_comments, strip_template_legend
from app.services.documents.stages_finalize import finalize_response
from app.services.documents.templates import _insert_receipts_table_if_marker, build_safe_docx_filename


_TEMPLATES_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "templates"))
_ADVANCE_TPL = os.path.join(_TEMPLATES_DIR, "service_note_advance.docx")


def _render_advance_memo_bytes(context: dict, with_receipt_images: bool = False) -> bytes:
    with open(_ADVANCE_TPL, "rb") as f:
        raw_tpl = f.read()
    norm_tpl, _ = _normalize_docx_bytes(raw_tpl)
    tpl = DocxTemplate(BytesIO(norm_tpl))

    ctx = dict(context)
    tmp_img = None
    try:
        png_paths: list[str] = []
        if with_receipt_images:
            tmp_img = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            Image.new("RGB", (120, 200), "white").save(tmp_img.name)
            tmp_img.close()
            png_paths = [tmp_img.name]
            ctx.setdefault("receipts_table", RECEIPTS_TABLE_MARKER)
            ctx.setdefault("receipts_list", RECEIPTS_LIST_MARKER)
        else:
            ctx.setdefault("receipts_table", "")
            ctx.setdefault("receipts_list", "")

        render_docx(tpl, ctx)
        _insert_receipts_table_if_marker(tpl.docx, png_paths)
        buf = BytesIO()
        tpl.save(buf)
        buf.seek(0)
        return strip_template_legend(_strip_word_comments(buf.read()))
    finally:
        if tmp_img and os.path.exists(tmp_img.name):
            os.unlink(tmp_img.name)


def _assert_valid_ooxml_docx(raw_bytes: bytes) -> docx.Document:
    bio = BytesIO(raw_bytes)
    with zipfile.ZipFile(bio, "r") as z:
        assert z.testzip() is None, "Повреждённый ZIP-архив .docx (testzip != None)"
        names = z.namelist()
        assert len(names) == len(set(names)), f"Дублирующиеся записи в ZIP: {names}"
        assert "word/comments.xml" not in names, "word/comments.xml не должен оставаться в готовом .docx"
        assert "word/header1.xml" not in names, "Не должны создаваться пустые header*.xml при их отсутствии"

        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                xml_bytes = z.read(name)
                etree.fromstring(xml_bytes)
                assert "\ue001".encode("utf-8") not in xml_bytes, f"PUA-маркер \\uE001 остался в {name}"
                assert "\ue002".encode("utf-8") not in xml_bytes, f"PUA-маркер \\uE002 остался в {name}"

        doc_xml = z.read("word/document.xml")
        doc_str = doc_xml.decode("utf-8")
        assert doc_str.endswith("</w:sectPr></w:body></w:document>"), (
            "Нарушена структура body/sectPr в word/document.xml (вероятно неэкранированный XML)"
        )
        assert "CommentReference" not in doc_str

        root = etree.fromstring(doc_xml)
        w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        for p_el in root.iter(f"{w_ns}p"):
            nested_ps = [el for el in p_el.iter(f"{w_ns}p") if el is not p_el]
            assert not nested_ps, "Обнаружен вложенный <w:p> внутри <w:p> — Word не откроет документ"
            assert p_el.find(f"{w_ns}sectPr") is None, "<w:sectPr> попал внутрь <w:p>"

    return docx.Document(BytesIO(raw_bytes))


def test_advance_memo_with_xml_special_chars_and_control_chars_is_valid():
    """Спецсимволы `&`, `<...>`, `>`, кавычки и управляющие символы не ломают OOXML."""
    raw = _render_advance_memo_bytes({
        "customer_short_name": 'ООО "Ромашка" & Ко <VIP>',
        "customer_signatory_name_genitive": "Иванову И.И.",
        "initiator_role": "Руководитель <проекта>",
        "initiator_name": "Петров П.П.",
        "doc_kind": "advance",
        "today": "01.11.2026",
        "subject": 'Приобретение канцтоваров & материалов <срочно> "А4"\x00\x07\x0b\x0c\x1f',
        "contract_price_num": "15 000,00",
        "contract_price_words": "пятнадцать тысяч рублей 00 копеек",
        "responsible_person": "Сидоров С.С.",
        "service_deadline_date": "",
        "feo_path": "Расходы > Канцелярия & Оргтехника <2026>",
        "subsidy_name": 'Субсидия "Аванс & Оплата"',
        "items": [
            {"num": 1, "name": 'Бумага <А4> & "Снегурочка"', "total_price": "15 000,00"},
        ],
    })

    doc = _assert_valid_ooxml_docx(raw)
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "ЛЕГЕНДА" not in full_text
    assert "<срочно>" in full_text
    assert 'ООО "Ромашка" & Ко <VIP>' in full_text
    assert 'Бумага <А4> & "Снегурочка"' in full_text


def test_advance_memo_with_receipt_images_and_special_chars():
    """СЗ на аванс с InlineImage-чеками и спецсимволами собирается в валидный .docx."""
    raw = _render_advance_memo_bytes(
        {
            "customer_short_name": "АНО «ВСКС» & Партнёры",
            "subject": "Приобретение инвентаря <партия #1> & ГСМ",
            "doc_kind": "advance",
            "today": "05.11.2026",
            "items": [{"num": 1, "name": "Инвентарь <М>", "total_price": "2 500,00"}],
        },
        with_receipt_images=True,
    )
    doc = _assert_valid_ooxml_docx(raw)
    assert len(doc.tables) == 1
    assert "<партия #1>" in "\n".join(p.text for p in doc.paragraphs)


def test_finalize_response_bounds_long_filename_and_sanitizes_chars():
    """Длинное название закупки и спецсимволы не приводят к превышению MAX_PATH и кривому Content-Disposition."""
    raw = _render_advance_memo_bytes({"subject": "Приобретение", "items": []})
    long_subject = (
        "Приобретение расходных материалов, оборудования, комплектующих и "
        'прочих товаров: "спец/выпуск" <срочно> * ?' * 3
    )
    purchase = SimpleNamespace(
        subject=long_subject,
        registry_number='РЕЕ-2026/000123:тест*"<>|очень_длинный_номер_реестра',
    )

    out_buf, media_type, headers = finalize_response(
        BytesIO(raw), purchase, 42, "Служебная_записка_аванс", None
    )
    assert media_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    _assert_valid_ooxml_docx(out_buf.getvalue())

    cd = headers["Content-Disposition"]
    cd.encode("latin-1")
    assert "filename*=UTF-8''" in cd
    utf8_encoded = cd.split("filename*=UTF-8''", 1)[1]
    decoded_name = unquote(utf8_encoded)

    assert decoded_name.startswith("Служебная_записка_аванс_")
    assert decoded_name.endswith(".docx")
    assert len(decoded_name) <= 100
    for bad_ch in ('\\', '/', ':', '*', '?', '"', '<', '>', '|', '\r', '\n'):
        assert bad_ch not in decoded_name


def test_build_safe_docx_filename_always_ends_with_docx_within_limit():
    name = build_safe_docx_filename(
        "Договор_оказания_услуг_проживание_и_питание_и_ТЗ_к_договору",
        "Приобретение " + "очень_длинного_предмета_" * 6,
        "РЕЕ-2026/00999",
        max_len=100,
    )
    assert len(name) <= 100
    assert name.endswith(".docx")
    assert "/" not in name


def test_advance_memo_real_prod_tag_like_item_name_tcg200f_is_escaped():
    """Регрессия по реальному файлу с прода (РЕЕ-2026-04958):
    название позиции `<TCG200F-7.5M>` без autoescape ломало закрытие `<w:p>`
    и заглатывало последующие абзацы и `<w:sectPr>` внутрь `<w:p>`.
    """
    hdmi_item = (
        "Кабель HDMI-19M --- HDMI-19M ver 2.0+3D/Ethernet,"
        "2 фильтра 7.5m Telecom <TCG200F-7.5M>"
    )
    raw = _render_advance_memo_bytes(
        {
            "customer_short_name": "ВСКС",
            "customer_signatory_name_genitive": "Е.В. Козееву",
            "initiator_role": "Начальника отдела МТО",
            "initiator_name": "Цыганова Игоря Александровича",
            "doc_kind": "advance",
            "today": "09.12.2026",
            "subject": "Приобретение оборудования для проведения слёта",
            "contract_price_num": "57 134,88",
            "contract_price_words": "пятьдесят семь тысяч сто тридцать четыре рубля 88 копеек",
            "responsible_person": "Цыганов Игорь Александрович",
            "service_deadline_date": "",
            "feo_path": "Организация мероприятий → Организация и проведение Слета",
            "subsidy_name": "ФАДМ_2026",
            "items": [
                {
                    "num": 11,
                    "name": "Кабель HDMI-HDMI DEXP 10м D-4K100 [v2.0, коннектор металл]",
                    "total_price": "2 100,00",
                },
                {"num": 12, "name": hdmi_item, "total_price": "1 099,00"},
                {"num": 13, "name": "19Л ВОДА ARO Б/Г ПЭТ", "total_price": "3 423,00"},
            ],
        },
        with_receipt_images=True,
    )

    doc = _assert_valid_ooxml_docx(raw)
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert hdmi_item in full_text
    assert "19Л ВОДА ARO Б/Г ПЭТ" in full_text

    with zipfile.ZipFile(BytesIO(raw), "r") as z:
        doc_xml = z.read("word/document.xml").decode("utf-8")
        assert "&lt;TCG200F-7.5M&gt;" in doc_xml
        assert "<TCG200F-7.5M>" not in doc_xml


def test_contract_amendment_escapes_xml_special_chars():
    """Единый render_docx(..., apply_blanks=False) защищает и ДС от `<...>` / `&`."""
    from datetime import date
    from app.services.documents.contract_amendment import generate_contract_amendment_docx

    docx_bytes = generate_contract_amendment_docx(
        contract_data={"number": "№ 1 <VIP> & Ко", "date": date(2026, 4, 1), "city": "Москва"},
        amendment_data={
            "amendment_number": "1",
            "amendment_date": date(2026, 12, 9),
            "custom_clauses": ["Поставка <TCG200F-7.5M> & кабелей\x00\x07"],
        },
        customer_data={"full_name": "АНО <ВСКС> & Партнёры"},
        contractor_data={"full_name": "ООО <Поставщик> & Ко"},
    )
    doc = _assert_valid_ooxml_docx(docx_bytes)
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "<TCG200F-7.5M>" in text
    assert "АНО <ВСКС> & Партнёры" in text


def test_advance_memo_highlights_filled_yellow_and_blanks_red_pink():
    """Автозаполненные поля в СЗ подсвечены жёлтым (w:highlight=yellow),
    незаполненные Blank — красным текстом и розовой заливкой, а статичный текст
    шаблона остаётся без подсветки."""
    from docx.oxml.ns import qn
    from app.services.documents.blank_placeholders import (
        MISSING_COLOR_HEX,
        MISSING_PURCHASE_TEXT,
        MISSING_SHADING_FILL,
    )

    hdmi_item = "Кабель <TCG200F-7.5M> & Ко"
    raw = _render_advance_memo_bytes(
        {
            "customer_short_name": "ВСКС",
            "customer_signatory_name_genitive": "Е.В. Козееву",
            "initiator_role": "Начальника отдела МТО",
            "initiator_name": "Иванова И.И.",
            "doc_kind": "advance",
            "today": "09.12.2026",
            "subject": "Приобретение оборудования для слёта",
            "contract_price_num": "57 134,88",
            "contract_price_words": "пятьдесят семь тысяч сто тридцать четыре рубля 88 копеек",
            "responsible_person": "Иванов И.И.",
            "service_deadline_date": "",  # пустое поле -> Blank(MISSING_PURCHASE_TEXT)
            "feo_path": "Организация мероприятий",
            "subsidy_name": "ФАДМ_2026",
            "items": [{"num": 1, "name": hdmi_item, "total_price": "1 099,00"}],
        },
        with_receipt_images=True,
    )

    doc = _assert_valid_ooxml_docx(raw)
    yellow_runs: list[str] = []
    missing_runs: list[str] = []
    plain_runs: list[str] = []

    for p in doc.paragraphs:
        for r in p._p.findall(qn("w:r")):
            txt = "".join(t.text or "" for t in r.findall(qn("w:t")))
            rPr = r.find(qn("w:rPr"))
            hl = rPr.find(qn("w:highlight")) if rPr is not None else None
            color = rPr.find(qn("w:color")) if rPr is not None else None
            shd = rPr.find(qn("w:shd")) if rPr is not None else None
            if hl is not None and hl.get(qn("w:val")) == "yellow":
                yellow_runs.append(txt)
            elif (
                color is not None and color.get(qn("w:val")) == MISSING_COLOR_HEX
                and shd is not None and shd.get(qn("w:fill")) == MISSING_SHADING_FILL
            ):
                missing_runs.append(txt)
            elif txt.strip():
                plain_runs.append(txt)

    assert any("Приобретение оборудования для слёта" in t for t in yellow_runs)
    assert any("57 134,88" in t for t in yellow_runs)
    assert any(hdmi_item in t for t in yellow_runs)
    assert any(MISSING_PURCHASE_TEXT in t for t in missing_runs)
    assert not any(MISSING_PURCHASE_TEXT in t for t in yellow_runs)
    assert any("СЛУЖЕБНАЯ ЗАПИСКА" in t for t in plain_runs)
    assert not any("СЛУЖЕБНАЯ ЗАПИСКА" in t for t in yellow_runs)


def test_real_contract_template_renders_valid_ooxml_with_yellow_filled_fields():
    """Реальный шаблон договора (contract_goods_single.docx) корректно рендерится
    через render_docx: автозаполненные поля жёлтые, статичный текст без подсветки."""
    from docx.oxml.ns import qn

    contract_tpl_path = os.path.join(_TEMPLATES_DIR, "contract_goods_single.docx")
    with open(contract_tpl_path, "rb") as f:
        norm_tpl, _ = _normalize_docx_bytes(f.read())

    tpl = DocxTemplate(BytesIO(norm_tpl))
    ctx = {
        "contract_number": "Д-2026/777",
        "contract_city": "Москва",
        "contract_date": "09.12.2026",
        "contract_date_day": "09",
        "contract_date_month": "декабря",
        "contract_date_year": "2026",
        "customer_full_name": 'АНО "ВСКС" & Партнёры',
        "customer_short_name": "ВСКС",
        "contractor_full_name": "ООО «ТестПоставка <VIP>»",
        "contractor_short_name": "ООО «ТестПоставка <VIP>»",
        "subject": "Поставка оборудования <TCG200F-7.5M>",
        "contract_price_num": "125 000,00",
        "contract_price_words": "сто двадцать пять тысяч рублей 00 копеек",
        "delivery_date": "",  # пустое поле -> Blank
        "items": [{"num": 1, "name": "Оборудование <TCG200F-7.5M>", "quantity": 2, "unit": "шт", "unit_price": "62 500,00", "total_price": "125 000,00"}],
    }
    render_docx(tpl, ctx)
    buf = BytesIO()
    tpl.save(buf)
    raw = strip_template_legend(_strip_word_comments(buf.getvalue()))

    doc = _assert_valid_ooxml_docx(raw)
    yellow_texts: list[str] = []
    for p in doc.paragraphs:
        for r in p._p.findall(qn("w:r")):
            rPr = r.find(qn("w:rPr"))
            hl = rPr.find(qn("w:highlight")) if rPr is not None else None
            if hl is not None and hl.get(qn("w:val")) == "yellow":
                yellow_texts.append("".join(t.text or "" for t in r.findall(qn("w:t"))))
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    for r in p._p.findall(qn("w:r")):
                        rPr = r.find(qn("w:rPr"))
                        hl = rPr.find(qn("w:highlight")) if rPr is not None else None
                        if hl is not None and hl.get(qn("w:val")) == "yellow":
                            yellow_texts.append("".join(t.text or "" for t in r.findall(qn("w:t"))))

    joined_yellow = " | ".join(yellow_texts)
    assert "Д-2026/777" in joined_yellow
    assert "Москва" in joined_yellow
    assert 'АНО "ВСКС" & Партнёры' in joined_yellow
    assert "ООО «ТестПоставка <VIP>»" in joined_yellow
    assert "декабря" in joined_yellow


def test_collect_advance_contractors_dedup_order_and_fallback():
    """collect_advance_contractors: items + receipts, дедуп по ИНН/имени, fallback и контекст."""
    from app.services.documents.contexts_contractors import apply_advance_contractors_context, collect_advance_contractors
    p_multi = SimpleNamespace(
        purchase_method="advance",
        contractor=SimpleNamespace(name="ООО «Головной»", inn="7700000000"),
        items=[
            SimpleNamespace(contractor=SimpleNamespace(name="ООО «Озон»", inn="7704217370"), contractor_name=None, contractor_inn=None),
            SimpleNamespace(contractor=None, contractor_name="ИП Иванов И.И.", contractor_inn="770100000011"),
            SimpleNamespace(contractor=None, contractor_name='ООО "ОЗОН"', contractor_inn="7704 217 370"),
        ],
    )
    receipts = [
        SimpleNamespace(seller_name="ИП Иванов Иван Иванович", seller_inn="770100000011"),
        SimpleNamespace(seller_name="ООО «СДЭК»", seller_inn="7722327689"),
        SimpleNamespace(seller_name="  ооо «сдэк» ", seller_inn=None),
    ]
    assert collect_advance_contractors(p_multi, receipts=receipts) == ["ООО «Озон»", "ИП Иванов И.И.", "ООО «СДЭК»"]
    ctx = {"contractor_name": "ООО «Головной»", "contractor_short_name": "ООО «Головной»", "contractor_full_name": "ООО «Головной»"}
    apply_advance_contractors_context(ctx, p_multi, receipts=receipts)
    expected = "ООО «Озон», ИП Иванов И.И., ООО «СДЭК»"
    assert (ctx["contractors_list"], ctx["contractors_count"]) == (expected, 3)
    assert ctx["contractor_name"] == ctx["contractor_short_name"] == ctx["contractor_full_name"] == expected

    p_single = SimpleNamespace(purchase_method="advance", contractor=SimpleNamespace(name="ООО «Один»", inn="7711111111"), items=[])
    assert collect_advance_contractors(p_single) == ["ООО «Один»"]
    ctx_s = {"contractor_name": "ООО «Один»", "contractor_short_name": "ООО «Один»", "contractor_full_name": "Общество «Один»"}
    apply_advance_contractors_context(ctx_s, p_single)
    assert ctx_s["contractors_list"] == "ООО «Один»" and ctx_s["contractor_full_name"] == "Общество «Один»"


def test_template_variables_contains_contractors_list_and_renders_yellow():
    """{{contractors_list}} есть в TEMPLATE_VARIABLES и подсвечивается жёлтым в .docx."""
    from docx.oxml.ns import qn
    from app.services.documents.template_variables import TEMPLATE_VARIABLES

    vars_map = {v: desc for (v, desc, _, _) in TEMPLATE_VARIABLES if v}
    assert "{{contractors_list}}" in vars_map and "запятую" in vars_map["{{contractors_list}}"].lower()

    doc = docx.Document()
    doc.add_paragraph("Поставщики: {{ contractors_list }}")
    tpl_buf = BytesIO()
    doc.save(tpl_buf)
    tpl_buf.seek(0)
    tpl = DocxTemplate(tpl_buf)
    render_docx(tpl, {"contractors_list": "ООО «А», ИП Б"})
    out = BytesIO()
    tpl.save(out)
    rendered = _assert_valid_ooxml_docx(out.getvalue())
    yellow = [
        "".join(t.text or "" for t in r.findall(qn("w:t")))
        for p in rendered.paragraphs for r in p._p.findall(qn("w:r"))
        if (rPr := r.find(qn("w:rPr"))) is not None
        and (hl := rPr.find(qn("w:highlight"))) is not None and hl.get(qn("w:val")) == "yellow"
    ]
    assert any("ООО «А», ИП Б" in txt for txt in yellow)


def test_receipt_attachments_collects_receipts_photos_pdfs_and_dedups(tmp_path):
    """Сбор PNG: PurchaseReceipt (без raw_json) + JPEG с EXIF + PDF, без дубля из acceptance_docs."""
    import asyncio, fitz
    from app.services.documents.receipt_attachments import collect_receipt_png_paths_sync
    from app.services.documents.stages_receipts import build_contract_items_and_receipts_context

    jpg_path, pdf_path, dup_path = tmp_path / "photo.jpg", tmp_path / "scan.pdf", tmp_path / "check_1.png"
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 CW
    Image.new("RGB", (200, 100), "navy").save(jpg_path, format="JPEG", exif=exif.tobytes())
    pdf_doc = fitz.open()
    for idx in range(2):
        pdf_doc.new_page(width=200, height=300).insert_text((20, 40), f"Receipt page {idx + 1}")
    pdf_doc.save(str(pdf_path))
    pdf_doc.close()
    Image.new("RGB", (50, 50), "white").save(dup_path)

    purchase = SimpleNamespace(
        id=99, purchase_method="advance", acceptance_docs=[{"type": "Чек", "receipt_id": 10, "file_id": 101}],
        items=[SimpleNamespace(id=1, item_name="Товар", quantity=1, unit="шт", unit_price=100, total_price=100,
                               vat_on_top=None, contractor=None, contractor_name="ООО «Магазин»", contractor_inn="7701234567")],
        contractor=None, contract_items=[],
    )
    bare_receipt = SimpleNamespace(id=10, raw_json={"ticket": {"document": None}}, seller_name="ООО «Магазин»", seller_inn="7701234567")
    files = [
        SimpleNamespace(id=101, filepath=str(dup_path), filename="check_1.png", mime_type="image/png", content_hash="x"),
        SimpleNamespace(id=102, filepath=str(jpg_path), filename="photo.jpg", mime_type="image/jpeg", content_hash="y"),
        SimpleNamespace(id=103, filepath=str(pdf_path), filename="scan.pdf", mime_type="application/pdf", content_hash="z"),
    ]
    png_paths = collect_receipt_png_paths_sync(purchase, [bare_receipt], files)
    try:
        assert len(png_paths) == 4
        with Image.open(png_paths[1]) as rotated:
            assert rotated.size == (100, 200)
    finally:
        for p in png_paths:
            if os.path.exists(p): os.unlink(p)

    class _FakeDB:
        async def execute(self, q):
            sql = str(q)
            rows = [bare_receipt] if "purchase_receipts" in sql else (files if "purchase_files" in sql else [])
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    with open(_ADVANCE_TPL, "rb") as fh:
        tpl = DocxTemplate(BytesIO(fh.read()))
    ctx: dict = {}
    out_paths = asyncio.run(build_contract_items_and_receipts_context(ctx, purchase, _FakeDB(), tpl, 99, "service_note_advance"))
    try:
        assert len(out_paths) == len(ctx["receipts"]) == len(ctx["receipt_images"]) == 4
        assert len(ctx["receipts_small"]) == len(ctx["receipts_full"]) == 4
        assert (len(ctx["receipt_pairs"]), len(ctx["left_receipts"]), len(ctx["right_receipts"])) == (2, 2, 2)
        assert ctx["receipts_table"] == RECEIPTS_TABLE_MARKER
        assert ctx["receipts_list"] == RECEIPTS_LIST_MARKER
        assert ctx["contractors_list"] == "ООО «Магазин»"
    finally:
        for p in out_paths:
            if os.path.exists(p): os.unlink(p)


def _make_15_receipts_fixture(tmp_path):
    """Создаёт 15 PNG-чеков + purchase + fake db для тестов рендера чеков."""
    pngs = []
    files = []
    for idx in range(15):
        fpath = tmp_path / f"receipt_{idx + 1}.png"
        Image.new("RGB", (180, 300), "white").save(fpath)
        pngs.append(str(fpath))
        files.append(SimpleNamespace(
            id=200 + idx, filepath=str(fpath), filename=f"receipt_{idx + 1}.png",
            mime_type="image/png", content_hash=f"h{idx}",
        ))
    purchase = SimpleNamespace(
        id=150, purchase_method="advance",
        acceptance_docs=[{"type": "Чек", "file_id": f.id} for f in files],
        items=[SimpleNamespace(
            id=1, item_name="Товар", quantity=1, unit="шт", unit_price=100, total_price=100,
            vat_on_top=None, contractor=None, contractor_name="ООО «Поставщик-15»", contractor_inn="7701234567",
        )],
        contractor=None, contract_items=[],
    )

    class _FakeDB:
        async def execute(self, q):
            sql = str(q)
            rows = files if "purchase_files" in sql else []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    return purchase, _FakeDB(), pngs


def _count_inline_pictures_in_table(tbl) -> int:
    from docx.oxml.ns import qn
    return len(tbl._tbl.findall(".//" + qn("w:drawing")))


def test_single_column_left_or_right_receipts_gets_all_15_and_two_columns_split(tmp_path):
    """Одноколоночный шаблон только с right_receipts или left_receipts получает ВСЕ 15 чеков;
    шаблон с обоими потоками по-прежнему делит 8 + 7 = 15."""
    import asyncio
    from app.services.documents.stages_receipts import build_contract_items_and_receipts_context

    purchase, fake_db, _ = _make_15_receipts_fixture(tmp_path)

    def _build_tpl(cols_tags: list[str]) -> DocxTemplate:
        d = docx.Document()
        t = d.add_table(rows=1, cols=len(cols_tags))
        for i, tag in enumerate(cols_tags):
            t.rows[0].cells[i].text = f"{{% for r in {tag} %}}{{{{ r }}}}{{% endfor %}}"
        buf = BytesIO()
        d.save(buf)
        buf.seek(0)
        return DocxTemplate(buf)

    for tag, expected_len in (("right_receipts", 15), ("left_receipts", 15)):
        ctx: dict = {}
        tpl = _build_tpl([tag])
        out = asyncio.run(build_contract_items_and_receipts_context(ctx, purchase, fake_db, tpl, 150, "service_note_advance"))
        try:
            assert len(ctx[tag]) == expected_len
            render_docx(tpl, ctx)
            saved = BytesIO()
            tpl.save(saved)
            rendered = _assert_valid_ooxml_docx(saved.getvalue())
            assert _count_inline_pictures_in_table(rendered.tables[0]) == 15
        finally:
            for p in out:
                if os.path.exists(p):
                    os.unlink(p)

    ctx_both: dict = {}
    tpl_both = _build_tpl(["left_receipts", "right_receipts"])
    out_both = asyncio.run(build_contract_items_and_receipts_context(ctx_both, purchase, fake_db, tpl_both, 150, "service_note_advance"))
    try:
        assert (len(ctx_both["left_receipts"]), len(ctx_both["right_receipts"])) == (8, 7)
    finally:
        for p in out_both:
            if os.path.exists(p):
                os.unlink(p)


def test_receipts_table_and_receipts_list_markers_render_15_receipts_and_cell_placement(tmp_path):
    """{{ receipts_table }} -> 8x2 (15 картинок); {{ receipts_list }} -> 15x1 (15 картинок);
    работает и внутри ячейки таблицы шаблона, а пустой non-advance оставляет абзац пустым без жёлтого следа."""
    from docx.oxml.ns import qn

    _, _, pngs = _make_15_receipts_fixture(tmp_path)

    # 1. {{ receipts_table }} -> 8x2, 15 картинок
    d2 = docx.Document()
    d2.add_paragraph("Чеки в 2 ряда:")
    d2.add_paragraph("{{ receipts_table }}")
    b2 = BytesIO()
    d2.save(b2)
    b2.seek(0)
    t2 = DocxTemplate(b2)
    render_docx(t2, {"receipts_table": RECEIPTS_TABLE_MARKER})
    assert _insert_receipts_table_if_marker(t2.docx, pngs) is True
    out2 = BytesIO()
    t2.save(out2)
    doc2 = _assert_valid_ooxml_docx(out2.getvalue())
    assert len(doc2.tables) == 1
    assert (len(doc2.tables[0].rows), len(doc2.tables[0].columns)) == (8, 2)
    assert _count_inline_pictures_in_table(doc2.tables[0]) == 15

    # 2. {{ receipts_list }} -> 15x1, 15 картинок
    d1 = docx.Document()
    d1.add_paragraph("Чеки подряд:")
    d1.add_paragraph("{{ receipts_list }}")
    b1 = BytesIO()
    d1.save(b1)
    b1.seek(0)
    t1 = DocxTemplate(b1)
    render_docx(t1, {"receipts_list": RECEIPTS_LIST_MARKER})
    assert _insert_receipts_table_if_marker(t1.docx, pngs) is True
    out1 = BytesIO()
    t1.save(out1)
    doc1 = _assert_valid_ooxml_docx(out1.getvalue())
    assert len(doc1.tables) == 1
    assert (len(doc1.tables[0].rows), len(doc1.tables[0].columns)) == (15, 1)
    assert _count_inline_pictures_in_table(doc1.tables[0]) == 15

    # 3. Маркер внутри ячейки таблицы шаблона с другим текстом (остаётся вложенной, но без cantSplit/tblpPr)
    from docx.oxml import OxmlElement

    dc = docx.Document()
    outer = dc.add_table(rows=1, cols=2)
    outer.rows[0].cells[0].text = "Чеки:"
    outer.rows[0].cells[1].text = "{{ receipts_table }}"
    outer_tblPr = outer._tbl.find(qn("w:tblPr"))
    if outer_tblPr is None:
        outer_tblPr = OxmlElement("w:tblPr")
        outer._tbl.insert(0, outer_tblPr)
    outer_tblPr.append(OxmlElement("w:tblpPr"))
    outer_trPr = OxmlElement("w:trPr")
    outer_trPr.append(OxmlElement("w:cantSplit"))
    outer.rows[0]._tr.insert(0, outer_trPr)

    bc = BytesIO()
    dc.save(bc)
    bc.seek(0)
    tc = DocxTemplate(bc)
    render_docx(tc, {"receipts_table": RECEIPTS_TABLE_MARKER})
    assert _insert_receipts_table_if_marker(tc.docx, pngs[:3]) is True
    outc = BytesIO()
    tc.save(outc)
    doc_c = _assert_valid_ooxml_docx(outc.getvalue())
    nested_tables = doc_c.tables[0].rows[0].cells[1].tables
    assert len(nested_tables) == 1
    assert (len(nested_tables[0].rows), len(nested_tables[0].columns)) == (2, 2)
    assert _count_inline_pictures_in_table(nested_tables[0]) == 3
    assert doc_c.tables[0]._tbl.find(qn("w:tblPr")).find(qn("w:tblpPr")) is None
    assert doc_c.tables[0].rows[0]._tr.find(qn("w:trPr")).find(qn("w:cantSplit")) is None

    # 4. Non-advance (пустой маркер) не печатает заглушку и не оставляет жёлтый след
    de = docx.Document()
    de.add_paragraph("{{ receipts_table }}")
    de.add_paragraph("{{ receipts_list }}")
    be = BytesIO()
    de.save(be)
    be.seek(0)
    te = DocxTemplate(be)
    render_docx(te, {"receipts_table": "", "receipts_list": ""})
    assert _insert_receipts_table_if_marker(te.docx, []) is False
    oute = BytesIO()
    te.save(oute)
    doc_e = _assert_valid_ooxml_docx(oute.getvalue())
    assert all(p.text == "" for p in doc_e.paragraphs)
    for p in doc_e.paragraphs:
        for r in p._p.findall(qn("w:r")):
            rPr = r.find(qn("w:rPr"))
            hl = rPr.find(qn("w:highlight")) if rPr is not None else None
            assert hl is None or hl.get(qn("w:val")) != "yellow"


def test_updated_service_note_advance_template_renders_15_receipts_contractors_and_word_com(tmp_path):
    """Обновлённый шаблон service_note_advance.docx чисто рендерится с 15 чеками,
    {{contractors_list}}, жёлтой подсветкой, без комментариев, и открывается в Word COM (если установлен)."""
    import asyncio
    import subprocess
    from docx.oxml.ns import qn
    from app.services.documents.stages_receipts import build_contract_items_and_receipts_context
    from app.services.documents.template_variables import TEMPLATE_VARIABLES

    vars_order = [v for (v, _, _, _) in TEMPLATE_VARIABLES if v]
    idx_contr = vars_order.index("{{contractors_list}}")
    assert vars_order[idx_contr + 1] == "{{receipts_table}}"
    assert vars_order[idx_contr + 2] == "{{receipts_list}}"

    purchase, fake_db, _ = _make_15_receipts_fixture(tmp_path)
    with open(_ADVANCE_TPL, "rb") as f:
        raw_tpl = f.read()
    with zipfile.ZipFile(BytesIO(raw_tpl), "r") as zf:
        assert "word/comments.xml" not in zf.namelist()

    norm_tpl, _ = _normalize_docx_bytes(raw_tpl)
    tpl = DocxTemplate(BytesIO(norm_tpl))
    ctx: dict = {
        "customer_short_name": "АНО «ВСКС»",
        "customer_signatory_name_genitive": "Е.В. Козееву",
        "initiator_role": "Начальника отдела МТО",
        "initiator_name": "Иванов И.И.",
        "doc_kind": "advance",
        "today": "10.12.2026",
        "subject": "Закупка по авансовому отчёту",
        "contract_price_num": "25 000,00",
        "contract_price_words": "двадцать пять тысяч рублей 00 копеек",
        "responsible_person": "Петров П.П.",
        "service_deadline_date": "20.12.2026",
        "feo_path": "1.2 Расходы на мероприятия",
        "subsidy_name": "ФАДМ_2026",
        "items": [{"num": 1, "name": "Расходный материал", "total_price": "25 000,00"}],
    }
    out_paths = asyncio.run(build_contract_items_and_receipts_context(ctx, purchase, fake_db, tpl, 150, "service_note_advance"))
    try:
        render_docx(tpl, ctx)
        assert _insert_receipts_table_if_marker(tpl.docx, out_paths) is True
        buf = BytesIO()
        tpl.save(buf)
        final_bytes = strip_template_legend(_strip_word_comments(buf.getvalue()))
    finally:
        for p in out_paths:
            if os.path.exists(p):
                os.unlink(p)

    doc = _assert_valid_ooxml_docx(final_bytes)
    assert len(doc.tables) == 1
    assert (len(doc.tables[0].rows), len(doc.tables[0].columns)) == (8, 2)
    assert _count_inline_pictures_in_table(doc.tables[0]) == 15

    yellow_texts = [
        "".join(t.text or "" for t in r.findall(qn("w:t")))
        for p in doc.paragraphs for r in p._p.findall(qn("w:r"))
        if (rPr := r.find(qn("w:rPr"))) is not None
        and (hl := rPr.find(qn("w:highlight"))) is not None and hl.get(qn("w:val")) == "yellow"
    ]
    assert any("ООО «Поставщик-15»" in txt for txt in yellow_texts)

    if sys.platform == "win32":
        out_docx = tmp_path / "advance_15_receipts.docx"
        out_docx.write_bytes(final_bytes)
        ps_cmd = (
            "$w = $null; try { "
            "$w = New-Object -ComObject Word.Application; $w.Visible = $false; $w.DisplayAlerts = 0; "
            f"$d = $w.Documents.Open('{str(out_docx)}', $false, $true); "
            "Write-Output ('WORD_COM_OK:' + $d.Tables.Count + ':' + $d.InlineShapes.Count); "
            "$d.Close([ref]$false) "
            "} finally { if ($w) { $w.Quit([ref]$false) } }"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=60)
        assert res.returncode == 0, f"Word COM failed: {res.stderr}"
        assert "WORD_COM_OK:1:15" in res.stdout


def test_receipts_table_inside_1x1_container_table_is_unwrapped_to_body_with_cant_split(tmp_path):
    """Если {{ receipts_table }} лежит в 1x1 внешней таблице-контейнере без другого текста,
    таблица чеков (7x2 на 14 чеков) выносится на верхний уровень <w:body>, внешняя 1x1
    таблица удаляется, а каждая строка <w:tr> получает <w:trPr><w:cantSplit/></w:trPr>."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    _, _, pngs = _make_15_receipts_fixture(tmp_path)
    pngs_14 = pngs[:14]

    d = docx.Document()
    d.add_paragraph("Приложение:")
    outer = d.add_table(rows=1, cols=1)
    outer.rows[0].cells[0].text = "{{ receipts_table }}"
    outer_tblPr = outer._tbl.find(qn("w:tblPr"))
    if outer_tblPr is None:
        outer_tblPr = OxmlElement("w:tblPr")
        outer._tbl.insert(0, outer_tblPr)
    outer_tblPr.append(OxmlElement("w:tblpPr"))
    outer_trPr = OxmlElement("w:trPr")
    outer_trPr.append(OxmlElement("w:cantSplit"))
    outer.rows[0]._tr.insert(0, outer_trPr)

    buf = BytesIO()
    d.save(buf)
    buf.seek(0)
    tpl = DocxTemplate(buf)
    render_docx(tpl, {"receipts_table": RECEIPTS_TABLE_MARKER})
    assert _insert_receipts_table_if_marker(tpl.docx, pngs_14) is True

    out = BytesIO()
    tpl.save(out)
    rendered = _assert_valid_ooxml_docx(out.getvalue())

    assert len(rendered.tables) == 1
    tbl = rendered.tables[0]
    assert tbl._tbl.getparent().tag == qn("w:body")
    assert (len(tbl.rows), len(tbl.columns)) == (7, 2)
    assert _count_inline_pictures_in_table(tbl) == 14
    for row in tbl.rows:
        assert not row.cells[0].tables
        trPr = row._tr.find(qn("w:trPr"))
        assert trPr is not None and trPr.find(qn("w:cantSplit")) is not None
