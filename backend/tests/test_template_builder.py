# -*- coding: utf-8 -*-
"""Тесты визуального конструктора шаблонов документов и живого предпросмотра."""
from __future__ import annotations

import base64
import os
import sys
import tempfile
from io import BytesIO

import pytest
from docx import Document
from docx.oxml.ns import qn
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.main import app
from app.services.documents.blank_placeholders import render_docx
from app.services.documents.doc_types import RECEIPTS_TABLE_MARKER
from app.services.documents.receipts_table import _insert_receipts_table_if_marker
from app.services.documents.template_html_docx import (
    docx_to_editor_html,
    editor_html_to_docx_bytes,
    sanitize_editor_html,
)
from app.services.documents.template_preview import (
    build_demo_context,
    render_template_preview,
)


def _make_sample_png_b64(width: int = 80, height: int = 40, color: str = "navy") -> str:
    img = Image.new("RGB", (width, height), color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_roundtrip_html_docx_html_preserves_formatting_table_image_and_jinja():
    png_b64 = _make_sample_png_b64(100, 50, "teal")
    src_html = (
        '<h2 style="text-align:center">Заголовок документа</h2>'
        '<p style="text-align:center"><b>Договор</b> с <i>{{ contractor_name }}</i> '
        'и <span style="color:#1E40AF">цветной текст</span></p>'
        '<p style="text-align:right">Разбитый тег: {{ <b>subject</b> }} и {{ receipts_table }}</p>'
        '<ul><li>Пункт 1</li><li>Пункт 2</li></ul>'
        '<table>'
        '<tr><th>Позиция</th><th>Сумма</th></tr>'
        '<tr><td>Услуга</td><td>{{ contract_price }}</td></tr>'
        '</table>'
        f'<p style="text-align:left"><img src="data:image/png;base64,{png_b64}" style="width:180px" /></p>'
    )

    docx_bytes = editor_html_to_docx_bytes(src_html)
    doc = Document(BytesIO(docx_bytes))

    # Проверяем, что Jinja-теги записаны цельными run'ами (не разорваны между <w:r>)
    all_runs_text = [r.text for p in doc.paragraphs for r in p.runs]
    assert any("{{ contractor_name }}" in t for t in all_runs_text)
    assert any("{{ subject }}" in t for t in all_runs_text)
    assert any("{{ receipts_table }}" in t for t in all_runs_text)
    assert len(doc.tables) == 1
    assert len(doc.inline_shapes) == 1

    # Проверяем ограничение ширины слишком большой картинки (до 15 см)
    huge_html = f'<p><img src="data:image/png;base64,{png_b64}" width="4000px" /></p>'
    huge_doc = Document(BytesIO(editor_html_to_docx_bytes(huge_html)))
    assert huge_doc.inline_shapes[0].width <= int(15.05 * 360000)

    out_html = docx_to_editor_html(docx_bytes)
    assert "<b>Договор</b>" in out_html
    assert "text-align:center" in out_html
    assert "text-align:right" in out_html
    assert "<table" in out_html
    assert "data:image/png;base64," in out_html
    assert "{{ contractor_name }}" in out_html
    assert "{{ subject }}" in out_html
    assert "{{ receipts_table }}" in out_html
    assert "<ul>" in out_html and "<li" in out_html


def test_xss_sanitization_strips_scripts_and_events():
    dirty = (
        '<p onclick="alert(1)">Безопасный <b>текст</b></p>'
        '<script>alert("xss")</script>'
        '<img src="data:image/png;base64,' + _make_sample_png_b64() + '" onerror="evil()" />'
        '<a href="javascript:alert(2)">ссылка</a>'
    )
    cleaned = sanitize_editor_html(dirty)
    assert "<script" not in cleaned.lower()
    assert "onclick" not in cleaned.lower()
    assert "onerror" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()
    assert "Безопасный" in cleaned


@pytest.mark.asyncio
async def test_preview_render_with_yellow_highlight_missing_pink_and_receipt_png():
    html = (
        '<p style="text-align:left">Поставщик: {{ contractor_short_name }}</p>'
        '<p style="text-align:left">Пустое поле: {{ subsidy_extra_clause_2 }}</p>'
        '<p style="text-align:center">{{ receipts_table }}</p>'
    )
    res = await render_template_preview(
        db=None,
        subsidy_id=1,
        doc_type="service_note_advance",
        html=html,
        purchase_id=None,
        current_user=None,
    )
    assert res["ok"] is True
    assert res["source_mode"] == "demo"
    assert res["docx_bytes"] is not None
    preview_html = res["preview_html"]
    assert "#FFF59D" in preview_html
    assert "#FFE4E6" in preview_html
    assert "data:image/png;base64," in preview_html
    assert "ООО «Ромашка»" in preview_html


def test_manual_render_docx_and_receipt_marker_to_editor_html():
    from docxtpl import DocxTemplate

    html = (
        '<p>Контрагент: {{ contractor_short_name }}</p>'
        '<p>{{ receipts_table }}</p>'
    )
    tpl_bytes = editor_html_to_docx_bytes(html)
    tpl = DocxTemplate(BytesIO(tpl_bytes))
    ctx = build_demo_context("service_note_advance")
    ctx["receipts_table"] = RECEIPTS_TABLE_MARKER

    tmp_png = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    try:
        Image.new("RGB", (120, 180), "white").save(tmp_png.name)
        tmp_png.close()
        render_docx(tpl, ctx, apply_blanks=True, highlight_filled=True)
        _insert_receipts_table_if_marker(tpl.docx, [tmp_png.name])
        out = BytesIO()
        tpl.save(out)
        rendered_html = docx_to_editor_html(out.getvalue())
        assert "#FFF59D" in rendered_html
        assert "data:image/png;base64," in rendered_html
    finally:
        if os.path.exists(tmp_png.name):
            os.unlink(tmp_png.name)


@pytest.mark.asyncio
async def test_broken_jinja_returns_ok_false_without_500():
    broken_html = "<p>Сломанный тег: {{ unclosed </p>"
    res = await render_template_preview(
        db=None,
        subsidy_id=1,
        doc_type="service_note_delivery",
        html=broken_html,
        purchase_id=None,
        current_user=None,
    )
    assert res["ok"] is False
    assert res["error"]
    assert res["docx_bytes"] is None


@pytest.mark.asyncio
async def test_real_stock_templates_convert_and_preview():
    for doc_type in ("service_note_advance", "approval_sheet"):
        res = await render_template_preview(
            db=None,
            subsidy_id=1,
            doc_type=doc_type,
            html=None,
            purchase_id=None,
            current_user=None,
        )
        assert res["ok"] is True, f"Failed preview for {doc_type}: {res.get('error')}"
        assert res["preview_html"]


def test_editor_routes_registered_in_app():
    paths = set(app.openapi()["paths"].keys())
    assert "/api/subsidies/{subsidy_id}/templates/{doc_type}/editor" in paths
    assert "/api/subsidies/{subsidy_id}/templates/{doc_type}/preview" in paths
    assert "/api/subsidies/{subsidy_id}/templates/{doc_type}/preview-docx" in paths
    assert "/api/subsidies/{subsidy_id}/templates/{doc_type}/save-html" in paths


def test_router_validation_and_save_html_422_on_broken_jinja(monkeypatch, tmp_path):
    from fastapi import HTTPException
    from app.routers import subsidy_template_editor as ste

    async def _fake_visible(user, subsidy_id, db):
        return None

    monkeypatch.setattr(ste, "ensure_subsidy_visible", _fake_visible)
    monkeypatch.setattr(ste, "SUBSIDY_TEMPLATES_DIR", str(tmp_path))

    import asyncio

    # 1) Неизвестный doc_type -> 400
    with pytest.raises(HTTPException) as exc_400:
        asyncio.run(ste.preview_template_html(
            subsidy_id=1,
            doc_type="unknown_doc_type",
            body=ste.TemplatePreviewRequest(html="<p>test</p>"),
            db=None,
            current_user=None,
        ))
    assert exc_400.value.status_code == 400

    # 2) save-html с битым Jinja -> 422
    with pytest.raises(HTTPException) as exc_422:
        asyncio.run(ste.save_template_from_html(
            subsidy_id=1,
            doc_type="service_note_delivery",
            body=ste.TemplateSaveHtmlRequest(html="<p>{{ unclosed</p>"),
            db=None,
            current_user=None,
        ))
    assert exc_422.value.status_code == 422

    # 3) save-html с валидным HTML -> сохраняет в {SUBSIDY_TEMPLATES_DIR}/subsidies/{subsidy_id}/{doc_type}.docx
    saved = asyncio.run(ste.save_template_from_html(
        subsidy_id=77,
        doc_type="service_note_delivery",
        body=ste.TemplateSaveHtmlRequest(html="<p><b>Шаблон</b> для {{ contractor_short_name }}</p>"),
        db=None,
        current_user=None,
    ))
    assert saved == {
        "ok": True,
        "doc_type": "service_note_delivery",
        "filename": "service_note_delivery.docx",
        "size": saved["size"],
    }
    expected_file = tmp_path / "subsidies" / "77" / "service_note_delivery.docx"
    assert expected_file.exists()
    assert saved["size"] == expected_file.stat().st_size

    # 4) Повторное сохранение создаёт бэкап {dest}.bak
    saved_v2 = asyncio.run(ste.save_template_from_html(
        subsidy_id=77,
        doc_type="service_note_delivery",
        body=ste.TemplateSaveHtmlRequest(html="<p><b>Шаблон v2</b></p>"),
        db=None,
        current_user=None,
    ))
    assert saved_v2["ok"] is True
    bak_file = tmp_path / "subsidies" / "77" / "service_note_delivery.docx.bak"
    assert bak_file.exists()


def test_borderless_table_and_column_widths_roundtrip():
    src_html = (
        '<table data-borderless="1" style="border-collapse:collapse;width:100%;border:none">'
        '<tr>'
        '<td style="border:none;width:70.0%;vertical-align:middle;text-align:left">Директор</td>'
        '<td style="border:none;width:30.0%;vertical-align:bottom;text-align:right">И.И. Иванов</td>'
        '</tr>'
        '</table>'
    )
    docx_bytes = editor_html_to_docx_bytes(src_html)
    doc = Document(BytesIO(docx_bytes))
    assert len(doc.tables) == 1

    tbl = doc.tables[0]._tbl
    borders = tbl.tblPr.find(qn("w:tblBorders"))
    assert borders is not None
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = borders.find(qn(f"w:{side}"))
        assert el is not None
        assert el.get(qn("w:val")) == "none"

    grid_cols = [int(g.get(qn("w:w"))) for g in tbl.tblGrid.findall(qn("w:gridCol"))]
    assert len(grid_cols) == 2
    assert pytest.approx(grid_cols[0] / sum(grid_cols), abs=0.02) == 0.70
    assert pytest.approx(grid_cols[1] / sum(grid_cols), abs=0.02) == 0.30

    out_html = docx_to_editor_html(docx_bytes)
    assert 'data-borderless="1"' in out_html
    assert "border:none" in out_html
    assert "width:70.0%" in out_html
    assert "width:30.0%" in out_html
    assert "vertical-align:middle" in out_html
    assert "vertical-align:bottom" in out_html


def test_order_purchase_tbl2_roundtrip_preserves_borderless_widths_and_margins():
    tpl_path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "templates", "order_purchase.docx")
    )
    assert os.path.exists(tpl_path)

    orig_doc = Document(tpl_path)
    orig_sec = orig_doc.sections[0]

    editor_html = docx_to_editor_html(tpl_path)
    assert 'data-borderless="1"' in editor_html
    assert "50.5%" in editor_html
    assert "49.5%" in editor_html

    roundtrip_bytes = editor_html_to_docx_bytes(editor_html, base_docx_path=tpl_path)
    rt_doc = Document(BytesIO(roundtrip_bytes))

    # Поля страницы сохраняются из базового шаблона, а не сбрасываются к 2.0 см
    rt_sec = rt_doc.sections[0]
    assert abs(rt_sec.left_margin - orig_sec.left_margin) < 5000
    assert abs(rt_sec.right_margin - orig_sec.right_margin) < 5000
    assert abs(rt_sec.top_margin - orig_sec.top_margin) < 5000

    # Таблица tbl[2] (должность и ФИО) остаётся без рамок и с ширинами ~50.5%/49.5%
    assert len(rt_doc.tables) >= 3
    tbl2 = rt_doc.tables[2]._tbl
    borders2 = tbl2.tblPr.find(qn("w:tblBorders"))
    assert borders2 is not None
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = borders2.find(qn(f"w:{side}"))
        assert el is not None and el.get(qn("w:val")) == "none"

    grid_cols2 = [int(g.get(qn("w:w"))) for g in tbl2.tblGrid.findall(qn("w:gridCol"))]
    assert len(grid_cols2) == 2
    assert pytest.approx(grid_cols2[0] / sum(grid_cols2), abs=0.02) == 0.505

    rt_html = docx_to_editor_html(roundtrip_bytes)
    assert 'data-borderless="1"' in rt_html
    assert "border:none" in rt_html


def test_word_com_opens_html_built_rendered_docx():
    import asyncio
    import gc

    win32com = pytest.importorskip("win32com.client")
    pythoncom = pytest.importorskip("pythoncom")

    png_b64 = _make_sample_png_b64(90, 45, "darkgreen")
    html = (
        '<h1 style="text-align:center">Тестовый документ</h1>'
        '<p style="text-align:left"><b>Контрагент:</b> {{ contractor_short_name }}</p>'
        '<table>'
        '<tr><th>№</th><th>Наименование</th></tr>'
        '<tr><td>1</td><td>{{ subject }}</td></tr>'
        '</table>'
        f'<p><img src="data:image/png;base64,{png_b64}" width="150px" /></p>'
    )
    res = asyncio.run(render_template_preview(
        db=None,
        subsidy_id=1,
        doc_type="service_note_delivery",
        html=html,
        purchase_id=None,
        current_user=None,
    ))
    assert res["ok"] is True and res["docx_bytes"]

    # Проверяем наличие жёлтой подсветки w:highlight на уровне XML
    doc_check = Document(BytesIO(res["docx_bytes"]))
    highlights = doc_check.element.body.findall(".//" + qn("w:highlight"))
    assert len(highlights) >= 1

    tmp_docx = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
    word = None
    wdoc = None
    pythoncom.CoInitialize()
    try:
        tmp_docx.write(res["docx_bytes"])
        tmp_docx.close()

        word = win32com.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        wdoc = word.Documents.Open(os.path.abspath(tmp_docx.name), ReadOnly=True, ConfirmConversions=False)
        assert wdoc.Paragraphs.Count >= 2
        assert wdoc.Tables.Count >= 1
        assert wdoc.InlineShapes.Count >= 1
    finally:
        if wdoc is not None:
            try:
                wdoc.Close(False)
            except Exception:
                pass
            wdoc = None
        gc.collect()
        if word is not None:
            try:
                word.Quit()
            except Exception:
                pass
            word = None
        gc.collect()
        pythoncom.CoUninitialize()
        if os.path.exists(tmp_docx.name):
            os.unlink(tmp_docx.name)
