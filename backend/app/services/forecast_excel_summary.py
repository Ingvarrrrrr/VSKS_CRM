"""Хелпер построения первого листа «Сводная» и общих квартальных таблиц Excel."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.services.forecast_excel_summary_tables import (  # noqa: F401
    _BOLD_FONT,
    _BORDER,
    _FEO_SHEET_REF,
    _GROUP_FILL,
    _GROUP_PAY_MUTED_FONT,
    _HEADER_FILL,
    _HEADER_FONT,
    _M_FILL,
    _MONEY_FMT,
    _PAY_FILL,
    _PAY_MUTED_FONT,
    _PCT_FMT,
    _Q_FILL,
    _REG_FONT,
    _SUMMARY_QUARTERS,
    _THIN,
    _TOTAL_FILL,
    estimate_text_height as _estimate_text_height,
    extract_year_keys,
    style_cmp_row,
    style_header,
    write_summary_table1,
    write_summary_table2,
)

_TYPE_LABELS = {
    "goods": "Товары",
    "services": "Услуги",
    "payroll": "ФОТ",
    "other": "Прочее",
}
_QUARTER_LABELS = (
    "Q1 (1 квартал)",
    "Q2 (2 квартал)",
    "Q3 (3 квартал)",
    "Q4 (4 квартал)",
)


def sum_formula(refs: List[str]) -> str:
    if not refs:
        return "=0"
    return f"=SUM({','.join(refs)})"


def style_row_cells(
    ws,
    row_idx: int,
    col_count: int,
    money_cols: Tuple[int, ...],
    *,
    fill=None,
    bold: bool = False,
) -> None:
    font = _BOLD_FONT if bold else _REG_FONT
    for c in range(1, col_count + 1):
        cell = ws.cell(row_idx, c)
        cell.border = _BORDER
        cell.font = font
        if fill is not None:
            cell.fill = fill
        if c in money_cols:
            cell.number_format = _MONEY_FMT
            cell.alignment = Alignment(horizontal="right", vertical="center")
        else:
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=(c in (1, 2)))


def write_quarters_types_table(
    ws,
    header_row: int,
    source_sheet_name: str,
    active_types: List[str],
    q_ranges: Dict[int, Tuple[int, int]],
) -> int:
    """Пишет таблицу Q1..Q4 с подстроками Товары/Услуги и нарастающими формулами =SUMIF/=SUM."""
    headers = [
        "Период / Тип",
        "Контрактация за квартал, ₽",
        "Оплата за квартал, ₽",
        "Контрактация (нарастающим), ₽",
        "Оплата (нарастающим), ₽",
        "Неоплачено по контрактам, ₽",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(header_row, c, h)
    style_header(ws, header_row, len(headers))

    s2_ref = f"'{source_sheet_name}'"
    cur_r = header_row + 1
    type_q_rows: Dict[str, List[int]] = {t: [] for t in active_types}

    for q_idx in range(1, 5):
        q_row = cur_r
        cur_r += 1
        s2_start, s2_end = q_ranges[q_idx]
        first_t_row = cur_r

        for t_key in active_types:
            tr = cur_r
            cur_r += 1
            t_label = _TYPE_LABELS.get(t_key, "Прочее")
            type_q_rows[t_key].append(tr)

            ws.cell(tr, 1, f"  {t_label}")
            ws.cell(tr, 2, f'=SUMIF({s2_ref}!$B${s2_start}:$B${s2_end},"{t_label}",{s2_ref}!$C${s2_start}:$C${s2_end})')
            ws.cell(tr, 3, f'=SUMIF({s2_ref}!$B${s2_start}:$B${s2_end},"{t_label}",{s2_ref}!$D${s2_start}:$D${s2_end})')
            if q_idx == 1:
                ws.cell(tr, 4, f"=B{tr}")
                ws.cell(tr, 5, f"=C{tr}")
            else:
                prev_tr = type_q_rows[t_key][-2]
                ws.cell(tr, 4, f"=D{prev_tr}+B{tr}")
                ws.cell(tr, 5, f"=E{prev_tr}+C{tr}")
            ws.cell(tr, 6, f"=D{tr}-E{tr}")

            ws.row_dimensions[tr].outline_level = 1
            ws.row_dimensions[tr].height = 19
            style_row_cells(ws, tr, 6, (2, 3, 4, 5, 6), fill=_PAY_FILL, bold=False)

        last_t_row = cur_r - 1
        ws.cell(q_row, 1, _QUARTER_LABELS[q_idx - 1])
        for col_i, col_let in ((2, "B"), (3, "C"), (4, "D"), (5, "E")):
            ws.cell(q_row, col_i, f"=SUM({col_let}{first_t_row}:{col_let}{last_t_row})")
        ws.cell(q_row, 6, f"=D{q_row}-E{q_row}")
        ws.row_dimensions[q_row].outline_level = 0
        ws.row_dimensions[q_row].height = 22
        style_row_cells(ws, q_row, 6, (2, 3, 4, 5, 6), fill=_Q_FILL, bold=True)

    tot_row = cur_r
    cur_r += 1
    tot_first_t = cur_r
    for t_key in active_types:
        tr = cur_r
        cur_r += 1
        q_rows = type_q_rows[t_key]
        ws.cell(tr, 1, f"  {_TYPE_LABELS.get(t_key, 'Прочее')}")
        ws.cell(tr, 2, sum_formula([f"B{r}" for r in q_rows]))
        ws.cell(tr, 3, sum_formula([f"C{r}" for r in q_rows]))
        ws.cell(tr, 4, f"=D{q_rows[-1]}")
        ws.cell(tr, 5, f"=E{q_rows[-1]}")
        ws.cell(tr, 6, f"=D{tr}-E{tr}")
        ws.row_dimensions[tr].outline_level = 1
        ws.row_dimensions[tr].height = 20
        style_row_cells(ws, tr, 6, (2, 3, 4, 5, 6), fill=_M_FILL, bold=True)

    tot_last_t = cur_r - 1
    ws.cell(tot_row, 1, "ИТОГО ЗА ГОД")
    for col_i, col_let in ((2, "B"), (3, "C"), (4, "D"), (5, "E")):
        ws.cell(tot_row, col_i, f"=SUM({col_let}{tot_first_t}:{col_let}{tot_last_t})")
    ws.cell(tot_row, 6, f"=D{tot_row}-E{tot_row}")
    ws.row_dimensions[tot_row].outline_level = 0
    ws.row_dimensions[tot_row].height = 23
    style_row_cells(ws, tot_row, 6, (2, 3, 4, 5, 6), fill=_TOTAL_FILL, bold=True)
    return tot_last_t


def write_summary_sheet(
    ws,
    forecast_data: Dict[str, Any],
    r_all_c: int,
    r_all_p: int,
    cumulative_meta: Optional[Dict[str, Any]] = None,
    base_comparison: Optional[Dict[str, Any]] = None,
) -> None:
    """Строит первый лист «Сводная» с % прогноза, % базы прошлых лет и пояснениями."""
    ws.title = "Сводная"
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    bc = base_comparison or forecast_data.get("base_comparison") or {}
    years = bc.get("years") or []
    year_keys = extract_year_keys(bc)

    ws.cell(
        1, 1,
        f"Прогноз расходов: {forecast_data['name']} ({forecast_data['target_year']} г.)",
    ).font = Font(bold=True, size=13)
    yr_desc = ", ".join(f"{y['year']} г. ({y['name']})" for y in years) if years else "без базовых субсидий"
    ws.cell(2, 1, f"Ед. изм.: руб. (нарастающим) и % от базы · База прошлых лет: {yr_desc}").font = _PAY_MUTED_FONT

    t1_end = write_summary_table1(ws, r_all_c, r_all_p, bc, year_keys)
    t2_end = write_summary_table2(ws, t1_end + 3, forecast_data, cumulative_meta, bc, year_keys)

    if years:
        ref_r = t2_end + 3
        ws.cell(ref_r, 1, "Справочник баз прошлых лет (знаменатели для %)").font = Font(bold=True, size=11)
        ref_r += 1
        ref_headers = ["Субсидия", "Год", "Вес", "База всего (₽)", "База Товары (₽)", "База Услуги (₽)", "Источник знаменателя"]
        for c, h in enumerate(ref_headers, start=1):
            ws.cell(ref_r, c, h)
        style_header(ws, ref_r, len(ref_headers))
        for y in years:
            ref_r += 1
            ws.cell(ref_r, 1, y["name"])
            ws.cell(ref_r, 2, y["year"])
            ws.cell(ref_r, 3, y["weight"])
            ws.cell(ref_r, 4, y["total_base"])
            ws.cell(ref_r, 5, y["goods_base"])
            ws.cell(ref_r, 6, y["services_base"])
            ws.cell(ref_r, 7, "Бюджет субсидии/ФЭО" if y.get("base_source") == "budget" else "Факт подтверждённых закупок")
            style_cmp_row(ws, ref_r, 7, (4, 5, 6), (), 7)

    expl_col = 8 + 2 * len(year_keys)
    ws.column_dimensions["A"].width = 30
    for c_idx in range(2, expl_col):
        ws.column_dimensions[get_column_letter(c_idx)].width = 20
    ws.column_dimensions[get_column_letter(expl_col)].width = 60

    ws.freeze_panes = "B6"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


build_summary_sheet = write_summary_sheet
