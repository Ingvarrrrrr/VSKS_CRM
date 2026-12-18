"""Выгрузка нарастающих показателей по субсидии (3 листа Excel с живыми формулами и группировкой)."""
from __future__ import annotations

from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.forecast_excel_summary import (
    _BOLD_FONT,
    _BORDER,
    _GROUP_FILL,
    _M_FILL,
    _MONEY_FMT,
    _PAY_FILL,
    _PAY_MUTED_FONT,
    _Q_FILL,
    _REG_FONT,
    _TOTAL_FILL,
    style_header,
    style_row_cells,
    sum_formula,
    write_quarters_types_table,
)
from app.services.subsidy_cumulative_data import (
    TYPE_LABELS,
    flatten_preorder,
    load_subsidy_cumulative_inputs,
    prepare_cumulative_tree,
    round2,
)

SHEET_1_NAME = "Кварталы (Товары-Услуги)"
SHEET_2_NAME = "Кварталы (ФЭО и Товары-Услуги)"
SHEET_3_NAME = "Уровни ФЭО (Товары-Услуги)"

_QUARTER_LABELS = (
    "Q1 (1 квартал)",
    "Q2 (2 квартал)",
    "Q3 (3 квартал)",
    "Q4 (4 квартал)",
)


def _estimate_height(text: str, col_width: int, min_h: float = 19.0) -> float:
    if not text:
        return min_h
    usable = max(14, col_width - 3)
    lines = sum(max(1, (len(p) + usable - 1) // usable) for p in (str(text).splitlines() or [""]))
    return max(min_h, 6.0 + lines * 14.0)


def _build_sheet2_quarters_feo(
    ws,
    subsidy_name: str,
    year: int,
    roots: List[Dict[str, Any]],
    flat_nodes: List[Dict[str, Any]],
    *,
    sheet_title: str = SHEET_2_NAME,
    title_prefix: str = "Кварталы по уровням ФЭО",
) -> Tuple[Dict[Tuple[str, int], int], Dict[int, Tuple[int, int]]]:
    ws.title = sheet_title
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, f"{title_prefix} — {subsidy_name} ({year} г.)").font = Font(bold=True, size=13)
    ws.cell(2, 1, "Ед. изм.: руб. · Нарастающий итог по категориям и уровням ФЭО").font = _PAY_MUTED_FONT

    headers = [
        "Квартал / Мероприятие / Уровень ФЭО",
        "Тип (Товары/Услуги)",
        "Контрактация за квартал, ₽",
        "Оплата за квартал, ₽",
        "Контрактация (нарастающим), ₽",
        "Оплата (нарастающим), ₽",
        "Неоплачено по контрактам, ₽",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(3, c, h)
    style_header(ws, 3, len(headers))

    cur_r = 4
    s2_rows: Dict[Tuple[str, int], int] = {}
    s2_q_ranges: Dict[int, Tuple[int, int]] = {}
    quarter_rows: List[int] = []
    prev_q_row: Optional[int] = None

    for q_idx in range(1, 5):
        q_row = cur_r
        cur_r += 1
        quarter_rows.append(q_row)

        m_start, m_end = (q_idx - 1) * 3, q_idx * 3
        cat_start = cur_r
        for node in flat_nodes:
            s2_rows[(node["uid"], q_idx)] = cur_r
            cur_r += 1
        s2_q_ranges[q_idx] = (cat_start, cur_r - 1)

        for node in flat_nodes:
            r = s2_rows[(node["uid"], q_idx)]
            uid = node["uid"]
            is_grp = bool(node["children"])
            code_pfx = f"{node['code']} " if node["code"] else ""
            title = ("  " * node["level"]) + code_pfx + node["name"]
            ws.cell(r, 1, title)
            ws.cell(r, 2, node["group_type_label"] if is_grp else TYPE_LABELS[node["item_type"]])

            if is_grp:
                ch_rows = [s2_rows[(ch["uid"], q_idx)] for ch in node["children"]]
                ws.cell(r, 3, sum_formula([f"C{cr}" for cr in ch_rows]))
                ws.cell(r, 4, sum_formula([f"D{cr}" for cr in ch_rows]))
            else:
                ws.cell(r, 3, round2(sum(node["c_months"][m_start:m_end])))
                ws.cell(r, 4, round2(sum(node["p_months"][m_start:m_end])))

            if q_idx == 1:
                ws.cell(r, 5, f"=C{r}")
                ws.cell(r, 6, f"=D{r}")
            else:
                prev_r = s2_rows[(uid, q_idx - 1)]
                ws.cell(r, 5, f"=E{prev_r}+C{r}")
                ws.cell(r, 6, f"=F{prev_r}+D{r}")
            ws.cell(r, 7, f"=E{r}-F{r}")

            ws.row_dimensions[r].outline_level = min(7, node["level"])
            ws.row_dimensions[r].height = _estimate_height(title, 58)
            style_row_cells(ws, r, 7, (3, 4, 5, 6, 7), fill=_GROUP_FILL if is_grp else None, bold=is_grp)

        root_rows = [s2_rows[(rt["uid"], q_idx)] for rt in roots]
        ws.cell(q_row, 1, _QUARTER_LABELS[q_idx - 1])
        ws.cell(q_row, 2, "Всего")
        ws.cell(q_row, 3, sum_formula([f"C{rr}" for rr in root_rows]))
        ws.cell(q_row, 4, sum_formula([f"D{rr}" for rr in root_rows]))
        ws.cell(q_row, 5, f"=C{q_row}" if prev_q_row is None else f"=E{prev_q_row}+C{q_row}")
        ws.cell(q_row, 6, f"=D{q_row}" if prev_q_row is None else f"=F{prev_q_row}+D{q_row}")
        ws.cell(q_row, 7, f"=E{q_row}-F{q_row}")
        prev_q_row = q_row
        ws.row_dimensions[q_row].outline_level = 0
        ws.row_dimensions[q_row].height = 22
        style_row_cells(ws, q_row, 7, (3, 4, 5, 6, 7), fill=_Q_FILL, bold=True)

    tot_r = cur_r
    ws.cell(tot_r, 1, "ИТОГО ЗА ГОД")
    ws.cell(tot_r, 2, "Всего")
    ws.cell(tot_r, 3, sum_formula([f"C{qr}" for qr in quarter_rows]))
    ws.cell(tot_r, 4, sum_formula([f"D{qr}" for qr in quarter_rows]))
    ws.cell(tot_r, 5, f"=E{quarter_rows[-1]}")
    ws.cell(tot_r, 6, f"=F{quarter_rows[-1]}")
    ws.cell(tot_r, 7, f"=E{tot_r}-F{tot_r}")
    ws.row_dimensions[tot_r].height = 23
    style_row_cells(ws, tot_r, 7, (3, 4, 5, 6, 7), fill=_TOTAL_FILL, bold=True)

    for c_idx, w in {1: 58, 2: 20, 3: 24, 4: 24, 5: 26, 6: 26, 7: 26}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    ws.auto_filter.ref = f"A3:G{tot_r}"
    ws.freeze_panes = "A4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    return s2_rows, s2_q_ranges


def _build_sheet1_quarters_types(
    ws,
    subsidy_name: str,
    year: int,
    active_types: List[str],
    s2_q_ranges: Dict[int, Tuple[int, int]],
) -> None:
    ws.title = SHEET_1_NAME
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, f"Нарастающие показатели по кварталам — {subsidy_name} ({year} г.)").font = Font(bold=True, size=13)
    ws.cell(2, 1, "Ед. изм.: руб. · Разбивка по типам: Товары / Услуги").font = _PAY_MUTED_FONT
    tot_last_t = write_quarters_types_table(ws, 3, SHEET_2_NAME, active_types, s2_q_ranges)

    for c_idx, w in {1: 30, 2: 24, 3: 24, 4: 26, 5: 26, 6: 26}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    ws.auto_filter.ref = f"A3:F{tot_last_t}"
    ws.freeze_panes = "A4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1


def _build_sheet3_feo_levels(
    ws,
    subsidy_name: str,
    year: int,
    flat_nodes: List[Dict[str, Any]],
    active_types: List[str],
    s2_rows: Dict[Tuple[str, int], int],
    *,
    sheet_title: str = SHEET_3_NAME,
    s2_sheet_name: str = SHEET_2_NAME,
    type_col_header: str = "Тип (Товары/Услуги)",
    total_label: str = "ВСЕГО ПО СУБСИДИИ",
    title_prefix: str = "Уровни ФЭО и нарастающие показатели",
) -> None:
    ws.title = sheet_title
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, f"{title_prefix} — {subsidy_name} ({year} г.)").font = Font(bold=True, size=13)
    ws.cell(2, 1, "Ед. изм.: руб. · Нарастающий итог по кварталам Q1–Q4").font = _PAY_MUTED_FONT

    headers = [
        "Код",
        "Мероприятие / Уровень ФЭО",
        type_col_header,
        "План ФЭО, ₽",
        "Контрактация Q1 (нараст.)",
        "Контрактация Q2 (нараст.)",
        "Контрактация Q3 (нараст.)",
        "Контрактация Q4 (нараст.)",
        "Оплата Q1 (нараст.)",
        "Оплата Q2 (нараст.)",
        "Оплата Q3 (нараст.)",
        "Оплата Q4 (нараст.)",
        "Неоплачено по контрактам, ₽",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(3, c, h)
    style_header(ws, 3, len(headers))

    s2_ref = f"'{s2_sheet_name}'"
    s3_rows = {node["uid"]: idx for idx, node in enumerate(flat_nodes, start=4)}
    last_tree_row = 3 + len(flat_nodes)
    cur_r = last_tree_row + 1

    for node in flat_nodes:
        r = s3_rows[node["uid"]]
        is_grp = bool(node["children"])
        title = ("  " * (node["level"] - 1)) + node["name"]
        ws.cell(r, 1, node["code"] or "")
        ws.cell(r, 2, title)
        ws.cell(r, 3, node["group_type_label"] if is_grp else TYPE_LABELS[node["item_type"]])

        if is_grp:
            ch_rows = [s3_rows[ch["uid"]] for ch in node["children"]]
            for col1b in range(4, 13):
                col_let = get_column_letter(col1b)
                ws.cell(r, col1b, sum_formula([f"{col_let}{cr}" for cr in ch_rows]))
        else:
            ws.cell(r, 4, float(node["annual_plan"]))
            for q_idx in range(1, 5):
                s2_r = s2_rows[(node["uid"], q_idx)]
                ws.cell(r, 4 + q_idx, f"={s2_ref}!E{s2_r}")
                ws.cell(r, 8 + q_idx, f"={s2_ref}!F{s2_r}")
        ws.cell(r, 13, f"=H{r}-L{r}")

        ws.row_dimensions[r].outline_level = min(7, node["level"] - 1)
        ws.row_dimensions[r].height = _estimate_height(title, 54)
        style_row_cells(ws, r, 13, tuple(range(4, 14)), fill=_GROUP_FILL if is_grp else None, bold=is_grp)

    itogo_start = cur_r
    type_row_map: Dict[str, int] = {}
    for t_key in active_types:
        r = cur_r
        cur_r += 1
        type_row_map[t_key] = r
        t_label = TYPE_LABELS[t_key]
        ws.cell(r, 2, f"ИТОГО {t_label}")
        ws.cell(r, 3, t_label)
        for col1b in range(4, 13):
            col_let = get_column_letter(col1b)
            ws.cell(r, col1b, f'=SUMIF($C$4:$C${last_tree_row},"{t_label}",{col_let}$4:{col_let}${last_tree_row})')
        ws.cell(r, 13, f"=H{r}-L{r}")
        ws.row_dimensions[r].height = 20
        style_row_cells(ws, r, 13, tuple(range(4, 14)), fill=_M_FILL, bold=True)
    itogo_end = cur_r - 1

    all_r = cur_r
    ws.cell(all_r, 2, total_label)
    ws.cell(all_r, 3, "Всего")
    for col1b in range(4, 13):
        col_let = get_column_letter(col1b)
        ws.cell(all_r, col1b, f"=SUM({col_let}{itogo_start}:{col_let}{itogo_end})")
    ws.cell(all_r, 13, f"=H{all_r}-L{all_r}")
    ws.row_dimensions[all_r].height = 23
    style_row_cells(ws, all_r, 13, tuple(range(4, 14)), fill=_TOTAL_FILL, bold=True)

    widths = {1: 12, 2: 54, 3: 20, 4: 18, 13: 22}
    for col1b in range(5, 13):
        widths[col1b] = 19
    for c_idx, w in widths.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    ws.auto_filter.ref = f"A3:M{all_r}"
    ws.freeze_panes = "C4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    return {
        "sheet_name": sheet_title,
        "type_rows": type_row_map,
        "all_row": all_r,
        "node_rows": s3_rows,
    }


def build_subsidy_cumulative_excel(
    subsidy_name: str,
    year: int,
    categories: List[Dict[str, Any]],
    contracting_by_cat: Dict[int, List[float]],
    payment_by_cat: Dict[int, List[float]],
    *,
    values_include_children: Optional[bool] = None,
) -> bytes:
    """Генерирует .xlsx с 3 листами нарастающих показателей по субсидии."""
    roots, active_types = prepare_cumulative_tree(
        categories, contracting_by_cat, payment_by_cat, values_include_children,
    )
    flat_nodes = flatten_preorder(roots)

    wb = Workbook()
    ws1 = wb.active
    ws2 = wb.create_sheet()
    ws3 = wb.create_sheet()

    s2_rows, s2_q_ranges = _build_sheet2_quarters_feo(ws2, subsidy_name, year, roots, flat_nodes)
    _build_sheet1_quarters_types(ws1, subsidy_name, year, active_types, s2_q_ranges)
    _build_sheet3_feo_levels(ws3, subsidy_name, year, flat_nodes, active_types, s2_rows)

    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


async def export_subsidy_cumulative_excel(
    db: AsyncSession,
    subsidy_id: int,
    org_id: Optional[int] = None,
) -> Tuple[str, bytes]:
    """Загружает субсидию из БД и формирует .xlsx с нарастающими показателями."""
    subsidy, cat_dicts, c_by_cat, p_by_cat = await load_subsidy_cumulative_inputs(db, subsidy_id, org_id)
    xlsx_bytes = build_subsidy_cumulative_excel(
        subsidy.name,
        int(subsidy.year),
        cat_dicts,
        c_by_cat,
        p_by_cat,
        values_include_children=False,
    )
    safe_name = "".join(ch if ch.isalnum() or ch in (" ", "-", "_") else "_" for ch in subsidy.name).strip()
    filename = f"Нарастающие_{safe_name or subsidy_id}_{subsidy.year}.xlsx"
    return filename, xlsx_bytes
