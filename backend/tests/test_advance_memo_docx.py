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
from app.services.documents.docx_normalization import _normalize_docx_bytes
from app.services.documents.docx_post import _strip_word_comments, strip_template_legend
from app.services.documents.stages_finalize import finalize_response
from app.services.documents.templates import build_safe_docx_filename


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
        if with_receipt_images:
            tmp_img = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            Image.new("RGB", (120, 200), "white").save(tmp_img.name)
            tmp_img.close()
            ctx["left_receipts"] = [InlineImage(tpl, tmp_img.name, width=Cm(4.5))]
            ctx["right_receipts"] = [InlineImage(tpl, tmp_img.name, width=Cm(4.5))]
        else:
            ctx.setdefault("left_receipts", [])
            ctx.setdefault("right_receipts", [])

        render_docx(tpl, ctx)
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
                etree.fromstring(z.read(name))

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
