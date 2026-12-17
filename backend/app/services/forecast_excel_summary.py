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


def style_header(ws, row_idx: int, col_count: int) -> None:
    for c in range(1, col_count + 1):
        cell = ws.cell(row_idx, c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[row_idx].height = 30


def build_summary_sheet(ws, forecast_data: Dict[str, Any], r_all_c: int, r_all_p: int) -> None:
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

    for c_idx, w in {1: 28, 2: 22, 3: 22, 4: 24, 5: 24, 6: 24}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w

    ws.freeze_panes = "A4"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
