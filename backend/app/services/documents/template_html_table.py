"""Рендеринг HTML-таблиц (рамки, ширины колонок, выравнивание) в python-docx."""
from __future__ import annotations

import re
from typing import Callable

from bs4 import Tag
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table

from .template_html_sanitize import parse_color_hex, parse_css_props


def is_border_none_css(style_str: str | None) -> bool:
    if not style_str:
        return False
    css = parse_css_props(style_str)
    b_val = (css.get("border") or css.get("border-style") or "").strip().lower()
    if b_val and (b_val.startswith("none") or re.match(r"^0(?:px|pt|cm|mm)?(?:\s|$)", b_val)):
        return True
    return bool(re.search(r"(?:^|;)\s*border\s*:\s*(?:none|0(?:px|pt|cm|mm)?)\b", style_str, re.I))


def is_html_table_borderless(tbl_tag: Tag, placements: list) -> bool:
    if str(tbl_tag.get("data-borderless") or "").strip().lower() in ("1", "true", "yes"):
        return True
    if is_border_none_css(tbl_tag.get("style")):
        return True
    if placements and all(is_border_none_css(cell_tag.get("style")) for _, _, _, _, cell_tag in placements):
        return True
    return False


def set_table_borders(table: Table, *, borderless: bool = False) -> None:
    tbl_pr = table._tbl.tblPr
    old = tbl_pr.find(qn("w:tblBorders"))
    if old is not None:
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        if borderless:
            b.set(qn("w:val"), "none")
            b.set(qn("w:sz"), "0")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "auto")
        else:
            b.set(qn("w:val"), "single")
            b.set(qn("w:sz"), "4")
            b.set(qn("w:space"), "0")
            b.set(qn("w:color"), "808080")
        borders.append(b)
    tbl_pr.append(borders)


def parse_css_width_twips(el: Tag, total_twips: int) -> int | None:
    css = parse_css_props(el.get("style"))
    raw = (css.get("width") or str(el.get("width") or "")).strip().lower()
    if not raw:
        return None
    raw = re.sub(r"\s*!important\s*$", "", raw).strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(%|cm|mm|px|pt)?$", raw)
    if not m:
        return None
    num, unit = float(m.group(1)), (m.group(2) or "px")
    if num <= 0:
        return None
    if unit == "%":
        return max(180, round(num * total_twips / 100.0))
    if unit == "cm":
        return max(180, round(num * 566.929))
    if unit == "mm":
        return max(180, round(num * 56.693))
    if unit == "pt":
        return max(180, round(num * 20.0))
    return max(180, round(num * 15.0))


def apply_table_col_widths(table: Table, col_widths: list[int | None], avail_twips: int) -> list[int] | None:
    if not any(w is not None for w in col_widths):
        return None
    known_sum = sum(w for w in col_widths if w is not None)
    missing = sum(1 for w in col_widths if w is None)
    fallback = max(720, (avail_twips - known_sum) // missing) if missing else 0
    resolved = [w if w is not None else fallback for w in col_widths]
    total_w = sum(resolved)
    if total_w <= 0:
        return None

    table.autofit = False
    tbl_pr = table._tbl.tblPr
    for tag_name in ("w:tblW", "w:tblLayout"):
        old = tbl_pr.find(qn(tag_name))
        if old is not None:
            tbl_pr.remove(old)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(total_w))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)

    grid = table._tbl.tblGrid
    if grid is not None:
        for gc in list(grid.findall(qn("w:gridCol"))):
            grid.remove(gc)
        for w in resolved:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), str(w))
            grid.append(gc)
    return resolved


def set_tc_width_and_valign(tc, width_twips: int | None, valign: str) -> None:
    tc_pr = tc.get_or_add_tcPr()
    if width_twips is not None and width_twips > 0:
        old_w = tc_pr.find(qn("w:tcW"))
        if old_w is not None:
            tc_pr.remove(old_w)
        tc_w = OxmlElement("w:tcW")
        tc_w.set(qn("w:w"), str(width_twips))
        tc_w.set(qn("w:type"), "dxa")
        tc_pr.append(tc_w)
    va_val = {"top": "top", "middle": "center", "center": "center", "bottom": "bottom"}.get(valign)
    if va_val:
        old_va = tc_pr.find(qn("w:vAlign"))
        if old_va is not None:
            tc_pr.remove(old_va)
        va = OxmlElement("w:vAlign")
        va.set(qn("w:val"), va_val)
        tc_pr.append(va)


def render_table_to_doc(
    container,
    tbl_tag: Tag,
    *,
    avail_twips: int,
    render_blocks_fn: Callable,
) -> None:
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
    table_avail = parse_css_width_twips(tbl_tag, avail_twips) or avail_twips
    borderless = is_html_table_borderless(tbl_tag, placements)

    col_widths: list[int | None] = [None] * max_cols
    colgroup = tbl_tag.find("colgroup", recursive=False)
    if colgroup is not None:
        for idx, col_el in enumerate(colgroup.find_all("col", recursive=False)):
            if idx < max_cols:
                col_widths[idx] = parse_css_width_twips(col_el, table_avail)
    for _, c_idx, cs, _, cell_tag in placements:
        if cs == 1 and col_widths[c_idx] is None:
            col_widths[c_idx] = parse_css_width_twips(cell_tag, table_avail)

    table = container.add_table(rows=len(tr_tags), cols=max_cols)
    set_table_borders(table, borderless=borderless)
    resolved_widths = apply_table_col_widths(table, col_widths, table_avail)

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
        cell_w = sum(resolved_widths[c_idx : c_idx + cs]) if resolved_widths else None
        valign = (css.get("vertical-align") or str(cell_tag.get("valign") or "")).strip().lower()
        set_tc_width_and_valign(cell._tc, cell_w, valign)
        cell_align = (css.get("text-align") or str(cell_tag.get("align") or "")).strip().lower()
        render_blocks_fn(
            cell,
            cell_tag,
            base_style={"bold": cell_tag.name.lower() == "th"},
            reuse_first_p=True,
            avail_twips=cell_w or table_avail,
            default_align=cell_align,
        )
