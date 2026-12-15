"""Конвертация HTML из визуального конструктора в .docx (и реэкспорт docx_to_editor_html).

- editor_html_to_docx_bytes: HTML -> валидный .docx (BeautifulSoup + python-docx +
  Pillow), защита целостности Jinja-тегов в одном <w:r>, ограничение ширины
  картинок до 15 см, XSS-санитизация HTML.
- docx_to_editor_html / sanitize_editor_html реэкспортируются для единой точки импорта.
"""
from __future__ import annotations

import base64
import re
from io import BytesIO
from typing import Any

from bs4 import BeautifulSoup, NavigableString, Tag
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image

from .filled_highlight import insert_rpr_child
from .template_docx_to_html import docx_to_editor_html  # noqa: F401
from .template_html_sanitize import (  # noqa: F401
    ALIGN_TO_DOCX,
    JINJA_TAG_RE,
    parse_color_hex,
    parse_css_props,
    parse_font_size_pt,
    sanitize_editor_html,
    split_by_style,
)

MAX_IMAGE_WIDTH_CM = 15.0
MAX_DECODED_IMAGE_BYTES = 10 * 1024 * 1024

_DATA_IMG_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|gif|webp|bmp|tiff);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)
_BLOCK_TAGS = frozenset({"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "blockquote"})
_HEADING_SIZES_PT = {"h1": 18.0, "h2": 15.0, "h3": 13.0, "h4": 11.5, "h5": 11.0, "h6": 10.5}


def _apply_run_style(run, style: dict[str, Any]) -> None:
    if style.get("bold"):
        run.bold = True
    if style.get("italic"):
        run.italic = True
    if style.get("underline"):
        run.underline = True
    if style.get("size_pt"):
        run.font.size = Pt(style["size_pt"])
    if style.get("color"):
        c_hex = style["color"]
        run.font.color.rgb = RGBColor(int(c_hex[0:2], 16), int(c_hex[2:4], 16), int(c_hex[4:6], 16))
    bg = style.get("bg")
    if bg:
        rpr = run._r.get_or_add_rPr()
        if bg in ("FFF59D", "FFFF00"):
            hl = OxmlElement("w:highlight")
            hl.set(qn("w:val"), "yellow")
            insert_rpr_child(rpr, hl)
        else:
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), bg)
            insert_rpr_child(rpr, shd)


def _decode_base64_image(img_tag: Tag) -> tuple[BytesIO, float] | None:
    src = (img_tag.get("src") or "").strip()
    m = _DATA_IMG_RE.match(src)
    if not m:
        return None
    b64_clean = re.sub(r"\s+", "", m.group(2))
    try:
        raw = base64.b64decode(b64_clean, validate=True)
    except Exception:
        return None
    if not raw or len(raw) > MAX_DECODED_IMAGE_BYTES:
        return None
    try:
        with Image.open(BytesIO(raw)) as im:
            im.verify()
        with Image.open(BytesIO(raw)) as im:
            w_px, _ = im.size
            if (im.format or "").upper() not in ("PNG", "JPEG"):
                out = BytesIO()
                im.convert("RGBA" if "A" in im.mode else "RGB").save(out, format="PNG")
                raw = out.getvalue()
    except Exception:
        return None

    width_cm = (w_px * 2.54 / 96.0) if w_px > 0 else 8.0
    css = parse_css_props(img_tag.get("style"))
    w_str = css.get("width") or str(img_tag.get("width") or "").strip()
    if w_str:
        m_w = re.match(r"^(\d+(?:\.\d+)?)\s*(px|cm|mm)?$", w_str.lower())
        if m_w:
            num, unit = float(m_w.group(1)), (m_w.group(2) or "px")
            width_cm = num if unit == "cm" else (num / 10.0 if unit == "mm" else num * 2.54 / 96.0)
    return BytesIO(raw), max(0.5, min(MAX_IMAGE_WIDTH_CM, width_cm))


def _collect_inline_tokens(node, style: dict[str, Any], out: list[tuple[str, Any, dict[str, Any]]]) -> None:
    if isinstance(node, NavigableString):
        txt = re.sub(r"[\r\n\t]+", " ", str(node))
        if not txt:
            return
        for idx, part in enumerate(txt.split("\u2003")):
            if idx > 0:
                out.append(("tab", None, dict(style)))
            if part:
                out.append(("text", part, dict(style)))
        return
    if not isinstance(node, Tag):
        return
    name = (node.name or "").lower()
    if name == "br":
        out.append(("br", None, dict(style)))
        return
    if name == "img":
        decoded = _decode_base64_image(node)
        if decoded:
            out.append(("img", decoded, dict(style)))
        return

    next_style = dict(style)
    if name in ("b", "strong"):
        next_style["bold"] = True
    elif name in ("i", "em"):
        next_style["italic"] = True
    elif name == "u":
        next_style["underline"] = True
    elif name == "font":
        col = parse_color_hex(node.get("color"))
        if col:
            next_style["color"] = col

    css = parse_css_props(node.get("style"))
    if css.get("font-weight") in ("bold", "700", "800", "900"):
        next_style["bold"] = True
    if css.get("font-style") == "italic":
        next_style["italic"] = True
    if "underline" in (css.get("text-decoration") or ""):
        next_style["underline"] = True
    c_hex = parse_color_hex(css.get("color"))
    if c_hex:
        next_style["color"] = c_hex
    bg_hex = parse_color_hex(css.get("background-color") or css.get("background"))
    if bg_hex and bg_hex != "FFFFFF":
        next_style["bg"] = bg_hex
    sz_pt = parse_font_size_pt(css.get("font-size"))
    if sz_pt:
        next_style["size_pt"] = sz_pt

    for child in node.children:
        _collect_inline_tokens(child, next_style, out)


def _render_inline_tokens_to_paragraph(para: Paragraph, tokens: list[tuple[str, Any, dict[str, Any]]]) -> None:
    if not tokens:
        return
    resolved: list[tuple[str, Any, dict[str, Any]]] = []
    idx = 0
    while idx < len(tokens):
        kind, val, st = tokens[idx]
        if kind != "text":
            resolved.append((kind, val, st))
            idx += 1
            continue
        chars: list[str] = []
        char_styles: list[dict[str, Any]] = []
        while idx < len(tokens) and tokens[idx][0] == "text":
            for ch in tokens[idx][1]:
                chars.append(ch)
                char_styles.append(tokens[idx][2])
            idx += 1
        full_txt = "".join(chars)
        pos = 0
        for m in JINJA_TAG_RE.finditer(full_txt):
            if m.start() > pos:
                resolved.extend(split_by_style(full_txt[pos:m.start()], char_styles[pos:m.start()]))
            resolved.append(("text", m.group(0), char_styles[m.start()]))
            pos = m.end()
        if pos < len(full_txt):
            resolved.extend(split_by_style(full_txt[pos:], char_styles[pos:]))

    if len(resolved) == 1 and resolved[0][0] == "br":
        return

    for kind, val, st in resolved:
        if kind == "text":
            _apply_run_style(para.add_run(val), st)
        elif kind == "br":
            para.add_run().add_break()
        elif kind == "tab":
            para.add_run().add_tab()
        elif kind == "img":
            bio, width_cm = val
            bio.seek(0)
            para.add_run().add_picture(bio, width=Cm(width_cm))


def _apply_paragraph_align(para: Paragraph, el: Tag) -> None:
    css = parse_css_props(el.get("style"))
    align = (css.get("text-align") or el.get("align") or "").strip().lower()
    if align in ALIGN_TO_DOCX:
        para.alignment = ALIGN_TO_DOCX[align]


def _set_table_borders(table: Table) -> None:
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "single")
        b.set(qn("w:sz"), "4")
        b.set(qn("w:space"), "0")
        b.set(qn("w:color"), "808080")
        borders.append(b)
    table._tbl.tblPr.append(borders)


def _render_table_to_doc(container, tbl_tag: Tag) -> None:
    tr_tags: list[Tag] = []
    for child in tbl_tag.children:
        if not isinstance(child, Tag):
            continue
        cname = (child.name or "").lower()
        if cname == "tr":
            tr_tags.append(child)
        elif cname in ("thead", "tbody", "tfoot"):
            tr_tags.extend(child.find_all("tr", recursive=False))
    if not tr_tags:
        return

    occupied: set[tuple[int, int]] = set()
    placements: list[tuple[int, int, int, int, Tag]] = []
    max_cols = 0
    for r_idx, tr in enumerate(tr_tags):
        c_idx = 0
        for cell_tag in tr.find_all(["th", "td"], recursive=False):
            while (r_idx, c_idx) in occupied:
                c_idx += 1
            cs = max(1, int(cell_tag.get("colspan") or 1)) if str(cell_tag.get("colspan") or "").isdigit() else 1
            rs = max(1, int(cell_tag.get("rowspan") or 1)) if str(cell_tag.get("rowspan") or "").isdigit() else 1
            placements.append((r_idx, c_idx, cs, rs, cell_tag))
            for rr in range(r_idx, r_idx + rs):
                for cc in range(c_idx, c_idx + cs):
                    occupied.add((rr, cc))
            c_idx += cs
            max_cols = max(max_cols, c_idx)

    if max_cols == 0:
        return
    table = container.add_table(rows=len(tr_tags), cols=max_cols)
    _set_table_borders(table)

    for r_idx, c_idx, cs, rs, cell_tag in placements:
        cell = table.cell(r_idx, c_idx)
        if cs > 1 or rs > 1:
            cell = cell.merge(table.cell(min(len(tr_tags) - 1, r_idx + rs - 1), min(max_cols - 1, c_idx + cs - 1)))
        css = parse_css_props(cell_tag.get("style"))
        bg_hex = parse_color_hex(css.get("background-color") or css.get("background"))
        if bg_hex and bg_hex != "FFFFFF":
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), bg_hex)
            cell._tc.get_or_add_tcPr().append(shd)
        _render_container_blocks(cell, cell_tag, base_style={"bold": cell_tag.name.lower() == "th"}, reuse_first_p=True)


def _render_container_blocks(
    container,
    html_node: Tag,
    *,
    base_style: dict[str, Any] | None = None,
    reuse_first_p: bool = False,
) -> None:
    used_first_p = False

    def _new_para(style_name: str | None = None) -> Paragraph:
        nonlocal used_first_p
        if reuse_first_p and not used_first_p and hasattr(container, "paragraphs") and container.paragraphs:
            used_first_p = True
            p = container.paragraphs[0]
            if style_name:
                try:
                    p.style = style_name
                except Exception:
                    pass
            return p
        return container.add_paragraph(style=style_name) if style_name else container.add_paragraph()

    inline_buf: list[Any] = []

    def _flush_inline():
        if not inline_buf:
            return
        tokens: list[tuple[str, Any, dict[str, Any]]] = []
        for item in inline_buf:
            _collect_inline_tokens(item, dict(base_style or {}), tokens)
        inline_buf.clear()
        if tokens and not all(k == "text" and not v.strip() for k, v, _ in tokens):
            _render_inline_tokens_to_paragraph(_new_para(), tokens)

    for child in html_node.children:
        if isinstance(child, NavigableString):
            if str(child).strip() or "\u2003" in str(child):
                inline_buf.append(child)
            continue
        if not isinstance(child, Tag):
            continue
        name = (child.name or "").lower()
        if name not in _BLOCK_TAGS:
            inline_buf.append(child)
            continue

        _flush_inline()
        if name == "table":
            _render_table_to_doc(container, child)
        elif name in ("ul", "ol"):
            style_name = "List Bullet" if name == "ul" else "List Number"
            for li in child.find_all("li", recursive=False):
                p = _new_para(style_name)
                _apply_paragraph_align(p, li)
                tokens: list[tuple[str, Any, dict[str, Any]]] = []
                for sub in li.children:
                    if not (isinstance(sub, Tag) and (sub.name or "").lower() in ("ul", "ol")):
                        _collect_inline_tokens(sub, dict(base_style or {}), tokens)
                _render_inline_tokens_to_paragraph(p, tokens)
                for nested in li.find_all(["ul", "ol"], recursive=False):
                    _render_container_blocks(container, nested, base_style=base_style)
        elif name in _HEADING_SIZES_PT:
            level = int(name[1])
            p = _new_para(f"Heading {level}" if level <= 4 else None)
            _apply_paragraph_align(p, child)
            h_style = dict(base_style or {})
            h_style.setdefault("bold", True)
            h_style.setdefault("size_pt", _HEADING_SIZES_PT[name])
            tokens = []
            _collect_inline_tokens(child, h_style, tokens)
            _render_inline_tokens_to_paragraph(p, tokens)
        elif name == "div" and any(isinstance(c, Tag) and (c.name or "").lower() in _BLOCK_TAGS for c in child.children):
            _render_container_blocks(container, child, base_style=base_style)
        else:
            p = _new_para()
            _apply_paragraph_align(p, child)
            tokens = []
            _collect_inline_tokens(child, dict(base_style or {}), tokens)
            _render_inline_tokens_to_paragraph(p, tokens)

    _flush_inline()


def editor_html_to_docx_bytes(html: str) -> bytes:
    """Конвертирует HTML из визуального конструктора в валидный .docx (байты)."""
    soup = BeautifulSoup(sanitize_editor_html(html or ""), "html.parser")
    root = soup.body if soup.body is not None else soup

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(2.0)

    _render_container_blocks(doc, root)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
