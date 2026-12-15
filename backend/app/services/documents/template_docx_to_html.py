"""Конвертация .docx -> чистый HTML для визуального редактора и живого предпросмотра."""
from __future__ import annotations

import base64
import html as _html
import re
from io import BytesIO
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from .template_html_sanitize import (
    ALIGN_FROM_DOCX,
    HIGHLIGHT_TO_HEX,
    JINJA_TAG_RE,
    sanitize_editor_html,
    split_by_style,
)

_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"


def _bool_rpr_flag(rpr, tag_local: str) -> bool:
    if rpr is None:
        return False
    el = rpr.find(qn(f"w:{tag_local}"))
    if el is None:
        return False
    val = (el.get(qn("w:val")) or "").strip().lower()
    if tag_local == "u":
        return val not in ("none", "0", "false")
    return val not in ("0", "false", "off")


def _extract_run_style(r_el) -> dict[str, Any]:
    rpr = r_el.find(qn("w:rPr"))
    style: dict[str, Any] = {
        "bold": _bool_rpr_flag(rpr, "b"),
        "italic": _bool_rpr_flag(rpr, "i"),
        "underline": _bool_rpr_flag(rpr, "u"),
        "color": None,
        "bg": None,
        "size_pt": None,
    }
    if rpr is None:
        return style

    col_el = rpr.find(qn("w:color"))
    if col_el is not None:
        cval = (col_el.get(qn("w:val")) or "").strip()
        if cval and cval.lower() != "auto" and re.fullmatch(r"[0-9a-fA-F]{6}", cval):
            style["color"] = f"#{cval.upper()}"

    hl_el = rpr.find(qn("w:highlight"))
    if hl_el is not None:
        hval = (hl_el.get(qn("w:val")) or "").strip()
        if hval and hval.lower() != "none":
            style["bg"] = HIGHLIGHT_TO_HEX.get(hval, HIGHLIGHT_TO_HEX.get(hval.lower(), "#FFF59D"))

    if not style["bg"]:
        shd_el = rpr.find(qn("w:shd"))
        if shd_el is not None:
            fill = (shd_el.get(qn("w:fill")) or "").strip()
            if fill and fill.lower() not in ("auto", "ffffff") and re.fullmatch(r"[0-9a-fA-F]{6}", fill):
                style["bg"] = f"#{fill.upper()}"

    sz_el = rpr.find(qn("w:sz"))
    if sz_el is not None:
        sval = (sz_el.get(qn("w:val")) or "").strip()
        if sval.isdigit() and int(sval) > 0:
            style["size_pt"] = int(sval) / 2.0

    return style


def _drawing_to_img_html(drawing_el, part) -> str:
    if part is None:
        return ""
    blip = drawing_el.find(f".//{{{_A_NS}}}blip")
    if blip is None:
        return ""
    r_id = blip.get(f"{{{_R_NS}}}embed") or blip.get(f"{{{_R_NS}}}link")
    if not r_id or r_id not in getattr(part, "rels", {}):
        return ""
    try:
        rel = part.rels[r_id]
        target = rel.target_part
        blob = getattr(target, "blob", None)
        if not blob:
            return ""
        ct = (getattr(target, "content_type", "") or "").lower()
        if ct not in ("image/png", "image/jpeg", "image/jpg", "image/gif", "image/webp"):
            with Image.open(BytesIO(blob)) as im:
                buf = BytesIO()
                im.convert("RGBA" if "A" in im.mode else "RGB").save(buf, format="PNG")
                blob = buf.getvalue()
                ct = "image/png"
        elif ct == "image/jpg":
            ct = "image/jpeg"
        b64 = base64.b64encode(blob).decode("ascii")
        width_css = ""
        ext_el = drawing_el.find(f".//{{{_WP_NS}}}extent")
        if ext_el is not None:
            cx_str = ext_el.get("cx")
            if cx_str and cx_str.isdigit() and int(cx_str) > 0:
                px = max(16, round(int(cx_str) / 9525))
                width_css = f";width:{px}px"
        return f'<img src="data:{ct};base64,{b64}" style="max-width:100%{width_css}" />'
    except Exception:
        return ""


def _iter_inline_runs(container_el):
    w_r = qn("w:r")
    w_hyperlink = qn("w:hyperlink")
    w_ins = qn("w:ins")
    w_sdt = qn("w:sdt")
    w_sdt_content = qn("w:sdtContent")
    for child in container_el:
        if child.tag == w_r:
            yield child
        elif child.tag in (w_hyperlink, w_ins):
            yield from _iter_inline_runs(child)
        elif child.tag == w_sdt:
            sc = child.find(w_sdt_content)
            if sc is not None:
                yield from _iter_inline_runs(sc)


def _format_styled_text(text: str, style: dict[str, Any]) -> str:
    if not text:
        return ""
    out = _html.escape(text, quote=False)
    css = []
    if style.get("color"):
        css.append(f"color:{style['color']}")
    if style.get("bg"):
        css.append(f"background-color:{style['bg']}")
    if style.get("size_pt"):
        sz = style["size_pt"]
        css.append(f"font-size:{int(sz) if sz.is_integer() else sz:g}pt")
    if css:
        out = f'<span style="{";".join(css)}">{out}</span>'
    if style.get("underline"):
        out = f"<u>{out}</u>"
    if style.get("italic"):
        out = f"<i>{out}</i>"
    if style.get("bold"):
        out = f"<b>{out}</b>"
    return out


def _paragraph_runs_to_html(p_el, part) -> str:
    tokens: list[tuple[str, Any, dict[str, Any]]] = []
    w_t, w_br, w_cr, w_tab, w_drawing, w_rpr = (
        qn("w:t"), qn("w:br"), qn("w:cr"), qn("w:tab"), qn("w:drawing"), qn("w:rPr")
    )

    for r_el in _iter_inline_runs(p_el):
        style = _extract_run_style(r_el)
        for child in r_el:
            if child.tag == w_rpr:
                continue
            if child.tag == w_t and child.text:
                tokens.append(("text", child.text, style))
            elif child.tag in (w_br, w_cr):
                tokens.append(("html", "<br />", {}))
            elif child.tag == w_tab:
                tokens.append(("html", "&emsp;", {}))
            elif child.tag == w_drawing:
                img_html = _drawing_to_img_html(child, part)
                if img_html:
                    tokens.append(("html", img_html, {}))

    if not tokens:
        return ""

    merged: list[tuple[str, Any, dict[str, Any]]] = []
    idx = 0
    while idx < len(tokens):
        kind, val, st = tokens[idx]
        if kind != "text":
            merged.append((kind, val, st))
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
                merged.extend(split_by_style(full_txt[pos:m.start()], char_styles[pos:m.start()]))
            merged.append(("text", m.group(0), char_styles[m.start()]))
            pos = m.end()
        if pos < len(full_txt):
            merged.extend(split_by_style(full_txt[pos:], char_styles[pos:]))

    return "".join(_format_styled_text(val, st) if kind == "text" else val for kind, val, st in merged)


def _paragraph_meta(p_el) -> tuple[str, str, str | None]:
    ppr = p_el.find(qn("w:pPr"))
    align, tag, list_kind = "left", "p", None
    if ppr is not None:
        jc = ppr.find(qn("w:jc"))
        if jc is not None:
            align = ALIGN_FROM_DOCX.get((jc.get(qn("w:val")) or "").strip().lower(), "left")
        pstyle = ppr.find(qn("w:pStyle"))
        low = ((pstyle.get(qn("w:val")) or "") if pstyle is not None else "").lower()
        m_h = re.match(r"^(?:heading|заголовок)\s*([1-4])$", low)
        if m_h:
            tag = f"h{m_h.group(1)}"
        elif "listnumber" in low or "list number" in low:
            list_kind = "ol"
        elif "listbullet" in low or "list bullet" in low or ppr.find(qn("w:numPr")) is not None:
            list_kind = "ul"
    return tag, align, list_kind


def _borders_all_none(borders_el) -> bool:
    if borders_el is None:
        return True
    children = list(borders_el)
    if not children:
        return True
    return all((b.get(qn("w:val")) or "").strip().lower() in ("", "none", "nil") for b in children)


def _style_has_visible_tbl_borders(part, style_id: str) -> bool:
    styles_obj = getattr(part, "styles", None)
    styles_el = getattr(styles_obj, "element", None) if styles_obj is not None else None
    if styles_el is None or not style_id:
        return False
    style_map = {st.get(qn("w:styleId")): st for st in styles_el.findall(qn("w:style")) if st.get(qn("w:styleId"))}
    cur_id: str | None = style_id
    for _ in range(6):
        if not cur_id or cur_id not in style_map:
            return False
        st = style_map[cur_id]
        tbl_pr = st.find(qn("w:tblPr"))
        if tbl_pr is not None:
            tbl_b = tbl_pr.find(qn("w:tblBorders"))
            if tbl_b is not None:
                return not _borders_all_none(tbl_b)
        based = st.find(qn("w:basedOn"))
        cur_id = based.get(qn("w:val")) if based is not None else None
    return False


def _is_table_borderless(tbl_el, part) -> bool:
    w_tr, w_tc, w_tcpr, w_tcborders = qn("w:tr"), qn("w:tc"), qn("w:tcPr"), qn("w:tcBorders")
    for tr in tbl_el.findall(w_tr):
        for tc in tr.findall(w_tc):
            tcpr = tc.find(w_tcpr)
            tcb = tcpr.find(w_tcborders) if tcpr is not None else None
            if tcb is not None and not _borders_all_none(tcb):
                return False

    tbl_pr = tbl_el.find(qn("w:tblPr"))
    if tbl_pr is not None:
        tbl_b = tbl_pr.find(qn("w:tblBorders"))
        if tbl_b is not None and len(list(tbl_b)) > 0:
            return _borders_all_none(tbl_b)
        tbl_st = tbl_pr.find(qn("w:tblStyle"))
        if tbl_st is not None:
            sid = (tbl_st.get(qn("w:val")) or "").strip()
            if _style_has_visible_tbl_borders(part, sid):
                return False
    return True


def _extract_grid_col_pcts(tbl_el) -> list[float] | None:
    tbl_grid = tbl_el.find(qn("w:tblGrid"))
    if tbl_grid is None:
        return None
    widths: list[int] = []
    for gc in tbl_grid.findall(qn("w:gridCol")):
        w_str = (gc.get(qn("w:w")) or "").strip()
        if w_str.isdigit() and int(w_str) > 0:
            widths.append(int(w_str))
        else:
            return None
    total = sum(widths)
    if not widths or total <= 0:
        return None
    return [w * 100.0 / total for w in widths]


def _extract_cell_width_pct(
    tcpr,
    col_idx: int,
    colspan: int,
    grid_pcts: list[float] | None,
    row_dxa_total: int | None,
) -> float | None:
    if tcpr is not None:
        tcw = tcpr.find(qn("w:tcW"))
        if tcw is not None:
            w_str = (tcw.get(qn("w:w")) or "").strip()
            w_type = (tcw.get(qn("w:type")) or "dxa").strip().lower()
            if w_str.isdigit() and int(w_str) > 0:
                if w_type == "pct":
                    return round(int(w_str) / 50.0, 1)
                if grid_pcts is not None and col_idx + colspan <= len(grid_pcts):
                    return round(sum(grid_pcts[col_idx : col_idx + colspan]), 1)
                if w_type in ("dxa", "") and row_dxa_total and row_dxa_total > 0:
                    return round(int(w_str) * 100.0 / row_dxa_total, 1)
    if grid_pcts is not None and col_idx + colspan <= len(grid_pcts):
        return round(sum(grid_pcts[col_idx : col_idx + colspan]), 1)
    return None


def _table_to_html(tbl_el, part) -> str:
    w_tr, w_tc, w_tcpr, w_gridspan, w_vmerge, w_shd, w_p, w_tbl = (
        qn("w:tr"), qn("w:tc"), qn("w:tcPr"), qn("w:gridSpan"), qn("w:vMerge"), qn("w:shd"), qn("w:p"), qn("w:tbl")
    )
    tr_list = tbl_el.findall(w_tr)
    if not tr_list:
        return ""

    borderless = _is_table_borderless(tbl_el, part)
    grid_pcts = _extract_grid_col_pcts(tbl_el)
    valign_map = {"top": "top", "center": "middle", "both": "middle", "bottom": "bottom"}

    grid_rows: list[list[dict[str, Any]]] = []
    active_vmerge: dict[int, dict[str, Any]] = {}
    for tr in tr_list:
        tc_list = tr.findall(w_tc)
        row_dxa_vals: list[int] = []
        for tc in tc_list:
            tcpr_r = tc.find(w_tcpr)
            tcw_r = tcpr_r.find(qn("w:tcW")) if tcpr_r is not None else None
            if tcw_r is not None and (tcw_r.get(qn("w:type")) or "dxa").lower() in ("dxa", ""):
                wv = (tcw_r.get(qn("w:w")) or "").strip()
                if wv.isdigit() and int(wv) > 0:
                    row_dxa_vals.append(int(wv))
        row_dxa_total = sum(row_dxa_vals) if len(row_dxa_vals) == len(tc_list) and row_dxa_vals else None

        row_cells: list[dict[str, Any]] = []
        col_idx = 0
        for tc in tc_list:
            tcpr = tc.find(w_tcpr)
            colspan = 1
            if tcpr is not None:
                gs = tcpr.find(w_gridspan)
                if gs is not None and (gs.get(qn("w:val")) or "").isdigit():
                    colspan = max(1, int(gs.get(qn("w:val"))))
            vm = tcpr.find(w_vmerge) if tcpr is not None else None
            if vm is not None and (vm.get(qn("w:val")) or "").strip().lower() != "restart" and col_idx in active_vmerge:
                active_vmerge[col_idx]["rowspan"] += 1
                col_idx += colspan
                continue
            bg = None
            valign = "top"
            if tcpr is not None:
                shd = tcpr.find(w_shd)
                if shd is not None:
                    fill = (shd.get(qn("w:fill")) or "").strip()
                    if fill and fill.lower() not in ("auto", "ffffff") and re.fullmatch(r"[0-9a-fA-F]{6}", fill):
                        bg = f"#{fill.upper()}"
                va = tcpr.find(qn("w:vAlign"))
                if va is not None:
                    valign = valign_map.get((va.get(qn("w:val")) or "").strip().lower(), "top")
            width_pct = _extract_cell_width_pct(tcpr, col_idx, colspan, grid_pcts, row_dxa_total)
            cell_desc = {
                "tc": tc,
                "colspan": colspan,
                "rowspan": 1,
                "bg": bg,
                "valign": valign,
                "width_pct": width_pct,
            }
            row_cells.append(cell_desc)
            if vm is not None and (vm.get(qn("w:val")) or "").strip().lower() == "restart":
                for c_off in range(colspan):
                    active_vmerge[col_idx + c_off] = cell_desc
            else:
                for c_off in range(colspan):
                    active_vmerge.pop(col_idx + c_off, None)
            col_idx += colspan
        grid_rows.append(row_cells)

    border_css = "border:none" if borderless else "border:1px solid #cbd5e1"
    rows_html: list[str] = []
    for row_cells in grid_rows:
        tds: list[str] = []
        for desc in row_cells:
            inner_parts: list[str] = []
            for ch in desc["tc"]:
                if ch.tag == w_p:
                    tag, align, _ = _paragraph_meta(ch)
                    inner = _paragraph_runs_to_html(ch, part)
                    inner_parts.append(f'<{tag} style="text-align:{align};margin:0">{inner or "<br />"}</{tag}>')
                elif ch.tag == w_tbl:
                    inner_parts.append(_table_to_html(ch, part))
            bg_css = f";background-color:{desc['bg']}" if desc["bg"] else ""
            width_css = f";width:{desc['width_pct']:.1f}%" if desc["width_pct"] and 0 < desc["width_pct"] <= 100 else ""
            attrs = [f'style="{border_css};padding:4px 6px;vertical-align:{desc["valign"]}{width_css}{bg_css}"']
            if desc["colspan"] > 1:
                attrs.append(f'colspan="{desc["colspan"]}"')
            if desc["rowspan"] > 1:
                attrs.append(f'rowspan="{desc["rowspan"]}"')
            tds.append(f'<td {" ".join(attrs)}>{"".join(inner_parts)}</td>')
        rows_html.append(f'<tr>{"".join(tds)}</tr>')

    if borderless:
        return f'<table data-borderless="1" style="border-collapse:collapse;width:100%;border:none"><tbody>{"".join(rows_html)}</tbody></table>'
    return f'<table style="border-collapse:collapse;width:100%"><tbody>{"".join(rows_html)}</tbody></table>'


def docx_to_editor_html(docx_source: str | bytes) -> str:
    """Конвертирует .docx (путь или байты) в чистый HTML для визуального редактора."""
    doc = Document(BytesIO(bytes(docx_source))) if isinstance(docx_source, (bytes, bytearray)) else Document(docx_source)
    part, w_p, w_tbl = doc.part, qn("w:p"), qn("w:tbl")
    chunks: list[str] = []
    open_list: str | None = None

    def _close_list():
        nonlocal open_list
        if open_list:
            chunks.append(f"</{open_list}>")
            open_list = None

    for child in doc.element.body:
        if child.tag == w_p:
            tag, align, list_kind = _paragraph_meta(child)
            inner = _paragraph_runs_to_html(child, part)
            if list_kind:
                if open_list != list_kind:
                    _close_list()
                    chunks.append(f"<{list_kind}>")
                    open_list = list_kind
                chunks.append(f'<li style="text-align:{align}">{inner or "<br />"}</li>')
            else:
                _close_list()
                chunks.append(f'<{tag} style="text-align:{align}">{inner or "<br />"}</{tag}>')
        elif child.tag == w_tbl:
            _close_list()
            chunks.append(_table_to_html(child, part))

    _close_list()
    return sanitize_editor_html("".join(chunks))
