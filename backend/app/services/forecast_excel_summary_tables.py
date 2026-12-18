"""Таблицы сравнения с базой прошлых лет и общие стили листа «Сводная»."""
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
_PCT_FMT = "0.0%"
_FEO_SHEET_REF = "'По статьям ФЭО'"

_SUMMARY_QUARTERS: Tuple[Tuple[str, List[Tuple[str, str]]], ...] = (
    ("Q1 (1 квартал)", [("Январь", "F"), ("Февраль", "G"), ("Март", "H")]),
    ("Q2 (2 квартал)", [("Апрель", "J"), ("Май", "K"), ("Июнь", "L")]),
    ("Q3 (3 квартал)", [("Июль", "N"), ("Август", "O"), ("Сентябрь", "P")]),
    ("Q4 (4 квартал)", [("Октябрь", "R"), ("Ноябрь", "S"), ("Декабрь", "T")]),
)


def style_header(ws, row_idx: int, col_count: int) -> None:
    for c in range(1, col_count + 1):
        cell = ws.cell(row_idx, c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[row_idx].height = 30


def estimate_text_height(text: str, col_width: int, min_h: float = 20.0) -> float:
    if not text:
        return min_h
    usable = max(20, col_width - 3)
    lines = sum(max(1, (len(p) + usable - 1) // usable) for p in (str(text).splitlines() or [""]))
    return max(min_h, 8.0 + lines * 14.0)


def extract_year_keys(bc: Optional[Dict[str, Any]]) -> List[str]:
    years = (bc or {}).get("years") or []
    if len(years) <= 1:
        return []
    counts: Dict[int, int] = {}
    for y in years:
        yr = int(y["year"])
        counts[yr] = counts.get(yr, 0) + 1
    return [
        str(y["year"]) if counts.get(int(y["year"]), 0) <= 1 else f"{y['year']} (#{y['subsidy_id']})"
        for y in years
    ]


def style_cmp_row(
    ws,
    row_idx: int,
    col_count: int,
    money_cols: Tuple[int, ...],
    pct_cols: Tuple[int, ...],
    expl_col: int,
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
        elif c in pct_cols:
            cell.number_format = _PCT_FMT
            cell.alignment = Alignment(horizontal="right", vertical="center")
        elif c == expl_col:
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        else:
            cell.alignment = Alignment(horizontal="left", vertical="center")


def _build_cmp_headers(first_col_title: str, year_keys: List[str]) -> Tuple[List[str], int, int, int, int, int, int]:
    headers = [
        first_col_title,
        "Прогноз Контрактация (₽)",
        "Прогноз Контрактация (%)",
        "База прошлых лет Контрактация (%)",
    ]
    for yk in year_keys:
        headers.append(f"База {yk} Контрактация (%)")
    p_amt_col = len(headers) + 1
    headers.extend(["Прогноз Оплата (₽)", "Прогноз Оплата (%)", "База прошлых лет Оплата (%)"])
    for yk in year_keys:
        headers.append(f"База {yk} Оплата (%)")
    headers.append("Пояснение (из чего сложился период)")
    return headers, 2, 3, 4, p_amt_col, p_amt_col + 1, p_amt_col + 2


def _fill_cmp_row_metrics(
    ws,
    row_idx: int,
    row_data: Dict[str, Any],
    plan_expr: str,
    c_amt_col: int,
    c_pct_col: int,
    c_base_col: int,
    p_amt_col: int,
    p_pct_col: int,
    p_base_col: int,
    expl_col: int,
    year_keys: List[str],
    *,
    is_formula_base: bool = False,
    src_row: int = 0,
    outline: int = 1,
    min_h: float = 20.0,
    fill=None,
    bold: bool = False,
) -> None:
    c_let, p_let = get_column_letter(c_amt_col), get_column_letter(p_amt_col)
    ws.cell(row_idx, c_pct_col, f"=IF({plan_expr}>0,{c_let}{row_idx}/{plan_expr},0)")
    ws.cell(row_idx, p_pct_col, f"=IF({plan_expr}>0,{p_let}{row_idx}/{plan_expr},0)")
    if is_formula_base:
        ws.cell(row_idx, c_base_col, f"={get_column_letter(c_base_col)}{src_row}")
        ws.cell(row_idx, p_base_col, f"={get_column_letter(p_base_col)}{src_row}")
        for idx, _ in enumerate(year_keys):
            ws.cell(row_idx, 5 + idx, f"={get_column_letter(5 + idx)}{src_row}")
            ws.cell(row_idx, p_base_col + 1 + idx, f"={get_column_letter(p_base_col + 1 + idx)}{src_row}")
    else:
        ws.cell(row_idx, c_base_col, float(row_data.get("base_avg_contracting_pct") or 0.0) / 100.0)
        ws.cell(row_idx, p_base_col, float(row_data.get("base_avg_payment_pct") or 0.0) / 100.0)
        for idx, yk in enumerate(year_keys):
            ws.cell(row_idx, 5 + idx, float((row_data.get("base_by_year_contracting_pct") or {}).get(yk, 0.0)) / 100.0)
            ws.cell(row_idx, p_base_col + 1 + idx, float((row_data.get("base_by_year_payment_pct") or {}).get(yk, 0.0)) / 100.0)
    expl_txt = str(row_data.get("explanation") or "")
    ws.cell(row_idx, expl_col, expl_txt)
    ws.row_dimensions[row_idx].outline_level = outline
    ws.row_dimensions[row_idx].height = estimate_text_height(expl_txt, 60, min_h)
    pct_cols = tuple(
        [c_pct_col, c_base_col]
        + list(range(5, 5 + len(year_keys)))
        + [p_pct_col, p_base_col]
        + list(range(p_base_col + 1, expl_col))
    )
    style_cmp_row(ws, row_idx, expl_col, (c_amt_col, p_amt_col), pct_cols, expl_col, fill=fill, bold=bold)


def write_summary_table1(
    ws,
    r_all_c: int,
    r_all_p: int,
    bc: Dict[str, Any],
    year_keys: List[str],
) -> int:
    ws.cell(4, 1, "Таблица 1. Нарастающим итогом по кварталам и месяцам — всего по субсидии").font = Font(bold=True, size=11)
    headers, c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col = _build_cmp_headers("Период", year_keys)
    expl_col = len(headers)
    for c, h in enumerate(headers, start=1):
        ws.cell(5, c, h)
    style_header(ws, 5, expl_col)

    plan_ref = f"{_FEO_SHEET_REF}!$E${r_all_c}"
    c_let, p_let = get_column_letter(c_amt_col), get_column_letter(p_amt_col)
    period_map = {row["key"]: row for row in (bc.get("periods_cumulative") or [])}

    cur_r = 6
    prev_m_row: Optional[int] = None
    m_global = 0
    for q_idx, (q_label, months) in enumerate(_SUMMARY_QUARTERS, start=1):
        q_row = cur_r
        cur_r += 1
        m_rows: List[int] = []
        for m_name, feo_col in months:
            m_row = cur_r
            cur_r += 1
            m_rows.append(m_row)
            m_global += 1
            ws.cell(m_row, 1, f"  {m_name}")
            if prev_m_row is None:
                ws.cell(m_row, c_amt_col, f"={_FEO_SHEET_REF}!{feo_col}{r_all_c}")
                ws.cell(m_row, p_amt_col, f"={_FEO_SHEET_REF}!{feo_col}{r_all_p}")
            else:
                ws.cell(m_row, c_amt_col, f"={c_let}{prev_m_row}+{_FEO_SHEET_REF}!{feo_col}{r_all_c}")
                ws.cell(m_row, p_amt_col, f"={p_let}{prev_m_row}+{_FEO_SHEET_REF}!{feo_col}{r_all_p}")
            _fill_cmp_row_metrics(
                ws, m_row, period_map.get(f"M{m_global}", {}), plan_ref,
                c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col, expl_col, year_keys,
            )
            prev_m_row = m_row

        end_m = m_rows[-1]
        ws.cell(q_row, 1, q_label)
        ws.cell(q_row, c_amt_col, f"={c_let}{end_m}")
        ws.cell(q_row, p_amt_col, f"={p_let}{end_m}")
        _fill_cmp_row_metrics(
            ws, q_row, period_map.get(f"Q{q_idx}", {}), plan_ref,
            c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col, expl_col, year_keys,
            outline=0, min_h=22.0, fill=_Q_FILL, bold=True,
        )

    tot_r = cur_r
    dec_row = prev_m_row or (tot_r - 1)
    ws.cell(tot_r, 1, "ИТОГО ЗА ГОД")
    ws.cell(tot_r, c_amt_col, f"={c_let}{dec_row}")
    ws.cell(tot_r, p_amt_col, f"={p_let}{dec_row}")
    _fill_cmp_row_metrics(
        ws, tot_r, period_map.get("M12", {}), plan_ref,
        c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col, expl_col, year_keys,
        is_formula_base=True, src_row=dec_row, outline=0, min_h=23.0, fill=_TOTAL_FILL, bold=True,
    )
    return tot_r


def write_summary_table2(
    ws,
    start_row: int,
    forecast_data: Dict[str, Any],
    cumulative_meta: Optional[Dict[str, Any]],
    bc: Dict[str, Any],
    year_keys: List[str],
) -> int:
    ws.cell(start_row, 1, "Таблица 2. Нарастающим итогом по кварталам — Товары, Услуги, Итого").font = Font(bold=True, size=11)
    hdr_r = start_row + 1
    headers, c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col = _build_cmp_headers("Категория / Период", year_keys)
    expl_col = len(headers)
    c_let, p_let = get_column_letter(c_amt_col), get_column_letter(p_amt_col)

    for c, h in enumerate(headers, start=1):
        ws.cell(hdr_r, c, h)
    style_header(ws, hdr_r, expl_col)

    levels_meta = (cumulative_meta or {}).get("levels_meta") or {}
    lvl_sheet = levels_meta.get("sheet_name") or "Уровни ФЭО (нараст.)"
    lvl_ref = f"'{lvl_sheet}'"
    lvl_all_row = levels_meta.get("all_row")

    type_q_map = {(row["item_type"], int(row["quarter"])): row for row in (bc.get("by_type_cumulative") or [])}
    by_type_summary = (forecast_data.get("summary") or {}).get("by_type") or {}
    goods_plan = float((type_q_map.get(("goods", 4)) or {}).get("annual_plan") or (by_type_summary.get("goods") or {}).get("annual_plan") or 0.0)
    serv_plan = float((type_q_map.get(("services", 4)) or {}).get("annual_plan") or (by_type_summary.get("services") or {}).get("annual_plan") or 0.0)
    tot_plan = float(forecast_data["summary"]["total_annual_plan"])
    exact_split = abs(tot_plan - (goods_plan + serv_plan)) < 0.05

    plan_ref_base = start_row + 20
    plan_refs = {"goods": f"$B${plan_ref_base}", "services": f"$B${plan_ref_base + 1}", "total": f"$B${plan_ref_base + 2}"}

    cur_r = hdr_r + 1
    q_rows_by_type: Dict[str, List[int]] = {}
    for t_key, t_label, grp_fill in (
        ("goods", "Товары", _GROUP_FILL),
        ("services", "Услуги", _GROUP_FILL),
        ("total", "Итого", _TOTAL_FILL),
    ):
        grp_r = cur_r
        cur_r += 1
        q_rows: List[int] = []
        plan_expr = plan_refs[t_key]
        for q_idx in range(1, 5):
            qr = cur_r
            cur_r += 1
            q_rows.append(qr)
            row_data = type_q_map.get((t_key, q_idx), {})
            ws.cell(qr, 1, f"  Q{q_idx} ({q_idx} квартал)")
            if t_key == "total" and exact_split:
                g_qr, s_qr = q_rows_by_type["goods"][q_idx - 1], q_rows_by_type["services"][q_idx - 1]
                ws.cell(qr, c_amt_col, f"={c_let}{g_qr}+{c_let}{s_qr}")
                ws.cell(qr, p_amt_col, f"={p_let}{g_qr}+{p_let}{s_qr}")
            elif t_key == "total" and lvl_all_row:
                ws.cell(qr, c_amt_col, f"={lvl_ref}!{get_column_letter(4 + q_idx)}{lvl_all_row}")
                ws.cell(qr, p_amt_col, f"={lvl_ref}!{get_column_letter(8 + q_idx)}{lvl_all_row}")
            else:
                ws.cell(qr, c_amt_col, float(row_data.get("forecast_contracting") or 0.0))
                ws.cell(qr, p_amt_col, float(row_data.get("forecast_payment") or 0.0))
            _fill_cmp_row_metrics(
                ws, qr, row_data, plan_expr,
                c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col, expl_col, year_keys,
                fill=_PAY_FILL if t_key == "total" else None,
            )

        q_rows_by_type[t_key] = q_rows
        q4_r = q_rows[-1]
        ws.cell(grp_r, 1, f"{t_label} (итог года / Q4)")
        ws.cell(grp_r, c_amt_col, f"={c_let}{q4_r}")
        ws.cell(grp_r, p_amt_col, f"={p_let}{q4_r}")
        _fill_cmp_row_metrics(
            ws, grp_r, type_q_map.get((t_key, 4), {}), plan_expr,
            c_amt_col, c_pct_col, c_base_col, p_amt_col, p_pct_col, p_base_col, expl_col, year_keys,
            is_formula_base=True, src_row=q4_r, outline=0, min_h=22.0, fill=grp_fill, bold=True,
        )

    p_r = plan_ref_base - 2
    ws.cell(p_r, 1, "План прогноза по типам (знаменатели для % Таблицы 2)").font = Font(bold=True, size=10)
    ws.cell(p_r + 1, 1, "Разрез")
    ws.cell(p_r + 1, 2, "План прогноза (₽)")
    style_header(ws, p_r + 1, 2)
    for offset, lbl, val in (
        (0, "Товары (факт. состав)", goods_plan),
        (1, "Услуги (факт. состав)", serv_plan),
        (2, "Итого", f"=B{plan_ref_base}+B{plan_ref_base + 1}" if exact_split else tot_plan),
    ):
        rr = plan_ref_base + offset
        ws.cell(rr, 1, lbl)
        ws.cell(rr, 2, val)
        style_cmp_row(ws, rr, 2, (2,), (), 0, fill=_M_FILL if offset == 2 else None, bold=(offset == 2))
    return plan_ref_base + 2
