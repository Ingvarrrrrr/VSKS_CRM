"""Хелпер построения первого листа «Сводная» (кварталы и месяцы в столбик) для Excel прогноза."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

_THIN = Side(style="thin", color="D1D5DB")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_HEADER_FILL = PatternFill("solid", fgColor="1E3A5F")
_GROUP_FILL = PatternFill("solid", fgColor="EEF2FF")
_TOTAL_FILL = PatternFill("solid", fgColor="E2E8F0")
_PAY_FILL = PatternFill("solid", fgColor="F8FAFC")
_Q_FILL = PatternFill("solid", fgColor="DBEAFE")
_M_FILL = PatternFill("solid", fgColor="F1F5F9")

_HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
_BOLD_FONT = Font(bold=True, size=10)
_REG_FONT = Font(size=10)
_PAY_MUTED_FONT = Font(color="4B5563", size=10)
_GROUP_PAY_MUTED_FONT = Font(bold=True, color="374151", size=10)
_MONEY_FMT = "#,##0.00"

# Точное соответствие колонок месяцев на листе «По статьям ФЭО»
_SUMMARY_QUARTERS: Tuple[Tuple[str, List[Tuple[str, str]]], ...] = (
    ("Q1 (1 квартал)", [("Январь", "F"), ("Февраль", "G"), ("Март", "H")]),
    ("Q2 (2 квартал)", [("Апрель", "J"), ("Май", "K"), ("Июнь", "L")]),
    ("Q3 (3 квартал)", [("Июль", "N"), ("Август", "O"), ("Сентябрь", "P")]),
    ("Q4 (4 квартал)", [("Октябрь", "R"), ("Ноябрь", "S"), ("Декабрь", "T")]),
)
_FEO_SHEET_REF = "'По статьям ФЭО'"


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


def style_header(ws, row_idx: int, col_count: int) -> None:
    for c in range(1, col_count + 1):
        cell = ws.cell(row_idx, c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[row_idx].height = 30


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


def build_summary_sheet(
    ws,
    forecast_data: Dict[str, Any],
    r_all_c: int,
    r_all_p: int,
    cumulative_meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Строит компактный первый лист «Сводная» (кварталы и месяцы в столбик)."""
    ws.title = "Сводная"
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    ws.cell(
        1, 1,
        f"Прогноз расходов: {forecast_data['name']} ({forecast_data['target_year']} г.)",
    ).font = Font(bold=True, size=13)
    ws.cell(2, 1, "Ед. изм.: руб.").font = _PAY_MUTED_FONT

    headers = [
        "Период (Квартал / Месяц)",
        "Контрактация за период, ₽",
        "Оплата за период, ₽",
        "Контрактация (нарастающим), ₽",
        "Оплата (нарастающим), ₽",
        "Неоплачено по контрактам, ₽",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(3, c, h)
    style_header(ws, 3, len(headers))

    cur_r = 4
    quarter_rows: List[int] = []
    prev_month_row: Optional[int] = None

    for q_label, months in _SUMMARY_QUARTERS:
        q_row = cur_r
        cur_r += 1
        quarter_rows.append(q_row)

        m_start = cur_r
        for m_name, feo_col in months:
            m_row = cur_r
            cur_r += 1
            ws.cell(m_row, 1, f"  {m_name}")
            ws.cell(m_row, 2, f"={_FEO_SHEET_REF}!{feo_col}{r_all_c}")
            ws.cell(m_row, 3, f"={_FEO_SHEET_REF}!{feo_col}{r_all_p}")
            if prev_month_row is None:
                ws.cell(m_row, 4, f"=B{m_row}")
                ws.cell(m_row, 5, f"=C{m_row}")
            else:
                ws.cell(m_row, 4, f"=D{prev_month_row}+B{m_row}")
                ws.cell(m_row, 5, f"=E{prev_month_row}+C{m_row}")
            ws.cell(m_row, 6, f"=D{m_row}-E{m_row}")
            prev_month_row = m_row

            ws.row_dimensions[m_row].outline_level = 1
            ws.row_dimensions[m_row].height = 19
            for c in range(1, 7):
                cell = ws.cell(m_row, c)
                cell.border = _BORDER
                cell.font = _REG_FONT
                cell.alignment = Alignment(
                    horizontal="left" if c == 1 else "right",
                    vertical="center",
                )
                if c >= 2:
                    cell.number_format = _MONEY_FMT

        m_end = cur_r - 1
        ws.cell(q_row, 1, q_label)
        ws.cell(q_row, 2, f"=SUM(B{m_start}:B{m_end})")
        ws.cell(q_row, 3, f"=SUM(C{m_start}:C{m_end})")
        ws.cell(q_row, 4, f"=D{m_end}")
        ws.cell(q_row, 5, f"=E{m_end}")
        ws.cell(q_row, 6, f"=D{q_row}-E{q_row}")
        ws.row_dimensions[q_row].outline_level = 0
        ws.row_dimensions[q_row].height = 22
        for c in range(1, 7):
            cell = ws.cell(q_row, c)
            cell.border = _BORDER
            cell.fill = _Q_FILL
            cell.font = _BOLD_FONT
            cell.alignment = Alignment(
                horizontal="left" if c == 1 else "right",
                vertical="center",
            )
            if c >= 2:
                cell.number_format = _MONEY_FMT

    tot_r = cur_r
    dec_row = prev_month_row or (tot_r - 1)
    ws.cell(tot_r, 1, "ИТОГО ЗА ГОД")
    ws.cell(tot_r, 2, "=" + "+".join(f"B{qr}" for qr in quarter_rows))
    ws.cell(tot_r, 3, "=" + "+".join(f"C{qr}" for qr in quarter_rows))
    ws.cell(tot_r, 4, f"=D{dec_row}")
    ws.cell(tot_r, 5, f"=E{dec_row}")
    ws.cell(tot_r, 6, f"=D{tot_r}-E{tot_r}")
    ws.row_dimensions[tot_r].height = 23
    for c in range(1, 7):
        cell = ws.cell(tot_r, c)
        cell.border = _BORDER
        cell.fill = _TOTAL_FILL
        cell.font = _BOLD_FONT
        cell.alignment = Alignment(
            horizontal="left" if c == 1 else "right",
            vertical="center",
        )
        if c >= 2:
            cell.number_format = _MONEY_FMT

    if cumulative_meta:
        block_title_r = tot_r + 3
        ws.cell(
            block_title_r,
            1,
            "Нарастающим по кварталам в разрезе Товары / Услуги",
        ).font = Font(bold=True, size=11)
        write_quarters_types_table(
            ws,
            header_row=block_title_r + 1,
            source_sheet_name=cumulative_meta["sheet_name"],
            active_types=cumulative_meta["active_types"],
            q_ranges=cumulative_meta["q_ranges"],
        )

    for c_idx, w in {1: 30, 2: 22, 3: 22, 4: 24, 5: 24, 6: 24}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w

    ws.freeze_panes = "A4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
