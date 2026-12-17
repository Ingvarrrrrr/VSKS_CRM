"""Генерация .xlsx для «Прогноза расходов» (6 листов, живые формулы, outline-группировка)."""
from __future__ import annotations

from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.services.forecast_excel_cumulative import build_forecast_cumulative_sheets
from app.services.forecast_excel_summary import (
    _BOLD_FONT,
    _BORDER,
    _GROUP_FILL,
    _GROUP_PAY_MUTED_FONT,
    _M_FILL,
    _MONEY_FMT,
    _PAY_FILL,
    _PAY_MUTED_FONT,
    _Q_FILL,
    _REG_FONT,
    _TOTAL_FILL,
    build_summary_sheet,
    style_header as _style_header,
)

_TYPE_LABELS = {
    "goods": "Товары",
    "services": "Услуги",
    "payroll": "ФОТ",
    "other": "Прочее",
}

_MODE_LABELS = {
    "history": "По истории",
    "uniform": "Равномерно 1/12",
    "event": "Мероприятие",
    "manual": "Вручную",
}

# Колонки месяца в Листе 1 (1-based индексы):
# F(6),G(7),H(8) | I(9)=Q1 | J(10),K(11),L(12) | M(13)=Q2 | N(14),O(15),P(16) | Q(17)=Q3 | R(18),S(19),T(20) | U(21)=Q4
_MONTH_COLS_1B = [6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20]
_Q_SUM_RANGES = [
    (9, "F", "H"),
    (13, "J", "L"),
    (17, "N", "P"),
    (21, "R", "T"),
]

def _estimate_row_height(text: str, col_width: int, min_h: float = 19.0, line_h: float = 14.0) -> float:
    if not text:
        return min_h
    usable = max(12, col_width - 3)
    lines = 0
    for part in str(text).splitlines() or [""]:
        lines += max(1, (len(part) + usable - 1) // usable)
    return max(min_h, 6.0 + lines * line_h)


def _sum_formula(refs: List[str]) -> str:
    if not refs:
        return "=0"
    return f"=SUM({','.join(refs)})"


def _write_quarter_and_year_formulas(ws, r: int) -> None:
    for q_col, c1, c2 in _Q_SUM_RANGES:
        cell = ws.cell(r, q_col, f"=SUM({c1}{r}:{c2}{r})")
        cell.number_format = _MONEY_FMT
        cell.font = _BOLD_FONT
    y_cell = ws.cell(r, 22, f"=SUM(I{r},M{r},Q{r},U{r})")
    y_cell.number_format = _MONEY_FMT
    y_cell.font = _BOLD_FONT


def _build_sheet1(ws, forecast_data: Dict[str, Any]) -> Tuple[int, int]:
    ws.title = "По статьям ФЭО"
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.sheet_properties.outlinePr.summaryRight = True
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, f"Прогноз расходов: {forecast_data['name']} ({forecast_data['target_year']} г.)").font = Font(bold=True, size=13)
    headers = [
        "№", "Статья ФЭО", "Тип", "Показатель", "План на год",
        "Янв", "Фев", "Мар", "Итого Q1",
        "Апр", "Май", "Июн", "Итого Q2",
        "Июл", "Авг", "Сен", "Итого Q3",
        "Окт", "Ноя", "Дек", "Итого Q4",
        "Итого год", "Основа расчёта",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(3, c, h)
    _style_header(ws, 3, len(headers))

    # Группировка колонок месяцев внутрь квартальных итогов
    for _, c1, c2 in _Q_SUM_RANGES:
        ws.column_dimensions.group(c1, c2, outline_level=1, hidden=False)

    items = forecast_data["items"]
    exclude_payroll = bool(forecast_data.get("exclude_payroll"))
    children_map: Dict[Optional[int], List[Dict[str, Any]]] = {}
    for it in items:
        children_map.setdefault(it.get("parent_id"), []).append(it)

    # Сначала резервируем номера строк: на каждую статью 2 строки (Контрактация + Оплата)
    item_rows: Dict[int, tuple[int, int]] = {}
    cur_r = 4
    for it in items:
        item_rows[it["id"]] = (cur_r, cur_r + 1)
        cur_r += 2

    leaf_rows_by_type: Dict[str, List[tuple[int, int]]] = {k: [] for k in _TYPE_LABELS}

    for it in items:
        r_c, r_p = item_rows[it["id"]]
        is_grp = bool(it["is_group"])
        lvl = max(1, int(it.get("level") or 1))
        outline = min(7, lvl - 1)
        type_lbl = _TYPE_LABELS.get(it["item_type"], "Прочее")
        basis_txt = it.get("match_reason") or _MODE_LABELS.get(it.get("mode", "history"), "")

        code_val = it.get("code") or ""
        indented_name = ("  " * (lvl - 1)) + it["name"]

        ws.cell(r_c, 1, code_val)
        ws.cell(r_c, 2, indented_name)
        ws.cell(r_c, 3, type_lbl)
        ws.cell(r_c, 4, "Контрактация")
        ws.cell(r_c, 23, basis_txt)

        ws.cell(r_p, 1, code_val)
        ws.cell(r_p, 2, indented_name)
        ws.cell(r_p, 3, type_lbl)
        ws.cell(r_p, 4, "Оплата")
        ws.cell(r_p, 23, basis_txt)

        if is_grp and children_map.get(it["id"]):
            ch_list = children_map[it["id"]]
            ch_c_rows = [item_rows[ch["id"]][0] for ch in ch_list]
            ch_p_rows = [item_rows[ch["id"]][1] for ch in ch_list]
            ws.cell(r_c, 5, _sum_formula([f"E{rr}" for rr in ch_c_rows]))
            ws.cell(r_p, 5, _sum_formula([f"E{rr}" for rr in ch_p_rows]))
            for m_idx, col1b in enumerate(_MONTH_COLS_1B):
                col_let = get_column_letter(col1b)
                ws.cell(r_c, col1b, _sum_formula([f"{col_let}{rr}" for rr in ch_c_rows]))
                ws.cell(r_p, col1b, _sum_formula([f"{col_let}{rr}" for rr in ch_p_rows]))
        else:
            excluded = exclude_payroll and it["item_type"] == "payroll"
            plan_val = 0.0 if excluded else float(it["annual_plan"])
            ws.cell(r_c, 5, plan_val)
            ws.cell(r_p, 5, f"=E{r_c}")
            c_m = [0.0] * 12 if excluded else it["contracting_months"]
            p_m = [0.0] * 12 if excluded else it["payment_months"]
            for m_idx, col1b in enumerate(_MONTH_COLS_1B):
                ws.cell(r_c, col1b, float(c_m[m_idx]))
                ws.cell(r_p, col1b, float(p_m[m_idx]))
            if not excluded:
                leaf_rows_by_type.setdefault(it["item_type"], []).append((r_c, r_p))

        _write_quarter_and_year_formulas(ws, r_c)
        _write_quarter_and_year_formulas(ws, r_p)

        col_b_width = 56
        col_w_width = 38
        row_h = max(
            _estimate_row_height(indented_name, col_b_width),
            _estimate_row_height(basis_txt, col_w_width),
        )
        for rr, is_pay in ((r_c, False), (r_p, True)):
            ws.row_dimensions[rr].outline_level = outline
            ws.row_dimensions[rr].height = row_h
            for c in range(1, 24):
                cell = ws.cell(rr, c)
                cell.border = _BORDER
                if c in (2, 23):
                    cell.alignment = Alignment(vertical="center", wrap_text=True)
                else:
                    cell.alignment = Alignment(vertical="center")
                if c in (5, *_MONTH_COLS_1B, 9, 13, 17, 21, 22):
                    cell.number_format = _MONEY_FMT
                if is_grp:
                    cell.fill = _GROUP_FILL
                    cell.font = _GROUP_PAY_MUTED_FONT if (is_pay and c in (1, 2, 3, 23)) else _BOLD_FONT
                elif is_pay:
                    cell.fill = _PAY_FILL
                    cell.font = _PAY_MUTED_FONT if c in (1, 2, 3, 23) else _REG_FONT
                else:
                    cell.font = _REG_FONT

    # Итоговые строки по типам + Всего
    type_total_rows: List[tuple[int, int]] = []
    for t_key, t_label in _TYPE_LABELS.items():
        r_tc, r_tp = cur_r, cur_r + 1
        cur_r += 2
        type_total_rows.append((r_tc, r_tp))
        pairs = leaf_rows_by_type.get(t_key, [])
        c_refs = [p[0] for p in pairs]
        p_refs = [p[1] for p in pairs]

        ws.cell(r_tc, 2, f"ИТОГО {t_label}")
        ws.cell(r_tc, 3, t_label)
        ws.cell(r_tc, 4, "Контрактация")
        ws.cell(r_tp, 2, f"ИТОГО {t_label}")
        ws.cell(r_tp, 3, t_label)
        ws.cell(r_tp, 4, "Оплата")

        ws.cell(r_tc, 5, _sum_formula([f"E{rr}" for rr in c_refs]))
        ws.cell(r_tp, 5, _sum_formula([f"E{rr}" for rr in p_refs]))
        for col1b in _MONTH_COLS_1B:
            col_let = get_column_letter(col1b)
            ws.cell(r_tc, col1b, _sum_formula([f"{col_let}{rr}" for rr in c_refs]))
            ws.cell(r_tp, col1b, _sum_formula([f"{col_let}{rr}" for rr in p_refs]))
        _write_quarter_and_year_formulas(ws, r_tc)
        _write_quarter_and_year_formulas(ws, r_tp)
        for rr in (r_tc, r_tp):
            for c in range(1, 24):
                cell = ws.cell(rr, c)
                cell.border = _BORDER
                cell.fill = _M_FILL
                cell.font = _BOLD_FONT
                if c in (5, *_MONTH_COLS_1B, 9, 13, 17, 21, 22):
                    cell.number_format = _MONEY_FMT

    # Общий итог
    r_all_c, r_all_p = cur_r, cur_r + 1
    ws.cell(r_all_c, 2, "ВСЕГО ПО ПРОГНОЗУ")
    ws.cell(r_all_c, 3, "Все")
    ws.cell(r_all_c, 4, "Контрактация")
    ws.cell(r_all_p, 2, "ВСЕГО ПО ПРОГНОЗУ")
    ws.cell(r_all_p, 3, "Все")
    ws.cell(r_all_p, 4, "Оплата")
    ws.cell(r_all_c, 5, _sum_formula([f"E{p[0]}" for p in type_total_rows]))
    ws.cell(r_all_p, 5, _sum_formula([f"E{p[1]}" for p in type_total_rows]))
    for col1b in _MONTH_COLS_1B:
        col_let = get_column_letter(col1b)
        ws.cell(r_all_c, col1b, _sum_formula([f"{col_let}{p[0]}" for p in type_total_rows]))
        ws.cell(r_all_p, col1b, _sum_formula([f"{col_let}{p[1]}" for p in type_total_rows]))
    _write_quarter_and_year_formulas(ws, r_all_c)
    _write_quarter_and_year_formulas(ws, r_all_p)
    for rr in (r_all_c, r_all_p):
        for c in range(1, 24):
            cell = ws.cell(rr, c)
            cell.border = _BORDER
            cell.fill = _TOTAL_FILL
            cell.font = _BOLD_FONT
            if c in (5, *_MONTH_COLS_1B, 9, 13, 17, 21, 22):
                cell.number_format = _MONEY_FMT

    widths = {1: 10, 2: 56, 3: 13, 4: 16, 5: 15, 22: 16, 23: 38}
    for col1b in range(6, 22):
        widths[col1b] = 13
    for c_idx, w in widths.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    ws.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{r_all_p}"
    ws.freeze_panes = "F4"
    return r_all_c, r_all_p


def _build_sheet2(ws, forecast_data: Dict[str, Any]) -> None:
    ws.title = "По кварталам и месяцам"
    ws.sheet_properties.outlinePr.summaryBelow = False
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, f"График по кварталам и месяцам — {forecast_data['name']} ({forecast_data['target_year']} г.)").font = Font(bold=True, size=13)
    headers = [
        "Период / Категория / Статья",
        "Тип",
        "Плановая контрактация",
        "Плановая оплата",
        "Накопительный разрыв",
        "Основа расчёта",
    ]
    for c, h in enumerate(headers, start=1):
        ws.cell(3, c, h)
    _style_header(ws, 3, len(headers))

    cur_r = 4
    quarter_rows: List[int] = []
    prev_month_row: Optional[int] = None

    for q_node in forecast_data["by_period"]:
        q_row = cur_r
        cur_r += 1
        quarter_rows.append(q_row)
        ws.cell(q_row, 1, q_node["label"])
        ws.row_dimensions[q_row].outline_level = 0
        month_rows: List[int] = []

        for m_node in q_node["months"]:
            m_row = cur_r
            cur_r += 1
            month_rows.append(m_row)
            ws.cell(m_row, 1, f"  {m_node['month_name']}")
            ws.row_dimensions[m_row].outline_level = 1

            item_rows: List[int] = []
            for p_it in m_node["items"]:
                ir = cur_r
                cur_r += 1
                item_rows.append(ir)
                code_pfx = f"{p_it['code']} " if p_it.get("code") else ""
                ws.cell(ir, 1, f"    {code_pfx}{p_it['name']}")
                ws.cell(ir, 2, _TYPE_LABELS.get(p_it["item_type"], "Прочее"))
                ws.cell(ir, 3, float(p_it["contracting"]))
                ws.cell(ir, 4, float(p_it["payment"]))
                ws.cell(ir, 5, f"=C{ir}-D{ir}")
                ws.cell(ir, 6, p_it.get("match_reason") or _MODE_LABELS.get(p_it["mode"], ""))
                ws.row_dimensions[ir].outline_level = 2
                for c in range(1, 7):
                    cell = ws.cell(ir, c)
                    cell.border = _BORDER
                    cell.font = _REG_FONT
                    if c in (3, 4, 5):
                        cell.number_format = _MONEY_FMT

            if item_rows:
                ws.cell(m_row, 3, f"=SUM(C{item_rows[0]}:C{item_rows[-1]})")
                ws.cell(m_row, 4, f"=SUM(D{item_rows[0]}:D{item_rows[-1]})")
            else:
                ws.cell(m_row, 3, 0.0)
                ws.cell(m_row, 4, 0.0)

            if prev_month_row is None:
                ws.cell(m_row, 5, f"=C{m_row}-D{m_row}")
            else:
                ws.cell(m_row, 5, f"=E{prev_month_row}+C{m_row}-D{m_row}")
            prev_month_row = m_row

            for c in range(1, 7):
                cell = ws.cell(m_row, c)
                cell.border = _BORDER
                cell.fill = _M_FILL
                cell.font = _BOLD_FONT
                if c in (3, 4, 5):
                    cell.number_format = _MONEY_FMT

        ws.cell(q_row, 3, _sum_formula([f"C{mr}" for mr in month_rows]))
        ws.cell(q_row, 4, _sum_formula([f"D{mr}" for mr in month_rows]))
        ws.cell(q_row, 5, f"=E{month_rows[-1]}" if month_rows else "=0")
        for c in range(1, 7):
            cell = ws.cell(q_row, c)
            cell.border = _BORDER
            cell.fill = _Q_FILL
            cell.font = _BOLD_FONT
            if c in (3, 4, 5):
                cell.number_format = _MONEY_FMT

    tot_r = cur_r
    ws.cell(tot_r, 1, "ИТОГО ЗА ГОД")
    ws.cell(tot_r, 3, _sum_formula([f"C{qr}" for qr in quarter_rows]))
    ws.cell(tot_r, 4, _sum_formula([f"D{qr}" for qr in quarter_rows]))
    ws.cell(tot_r, 5, f"=C{tot_r}-D{tot_r}")
    for c in range(1, 7):
        cell = ws.cell(tot_r, c)
        cell.border = _BORDER
        cell.fill = _TOTAL_FILL
        cell.font = _BOLD_FONT
        if c in (3, 4, 5):
            cell.number_format = _MONEY_FMT

    for c_idx, w in {1: 56, 2: 13, 3: 22, 4: 22, 5: 22, 6: 40}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    ws.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{tot_r}"
    ws.freeze_panes = "A4"


def _build_sheet3(ws, forecast_data: Dict[str, Any]) -> None:
    ws.title = "База и обоснование"
    ws.views.sheetView[0].showGridLines = True

    ws.cell(1, 1, "Параметры сценария и обоснование сопоставлений").font = Font(bold=True, size=13)
    meta_rows = [
        ("Название прогноза", forecast_data["name"]),
        ("Целевой год", forecast_data["target_year"]),
        ("Источник данных", forecast_data["source_type"]),
        ("Исключить ФОТ из итогов", "Да" if forecast_data.get("exclude_payroll") else "Нет"),
        ("Итого годовой план, ₽", forecast_data["summary"]["total_annual_plan"]),
        ("Итого контрактация, ₽", forecast_data["summary"]["contracting_total"]),
        ("Итого оплата, ₽", forecast_data["summary"]["payment_total"]),
    ]
    r = 3
    for k, v in meta_rows:
        ws.cell(r, 1, k).font = _BOLD_FONT
        c_val = ws.cell(r, 2, v)
        if isinstance(v, (int, float)) and k.endswith("₽"):
            c_val.number_format = _MONEY_FMT
        r += 1

    r += 1
    ws.cell(r, 1, "Исторические субсидии и веса").font = Font(bold=True, size=11)
    r += 1
    for c, h in enumerate(("ID", "Субсидия", "Год", "Вес"), start=1):
        ws.cell(r, c, h)
    _style_header(ws, r, 4)
    r += 1
    sub_start = r
    for s in forecast_data.get("source_subsidies") or []:
        ws.cell(r, 1, s["id"])
        ws.cell(r, 2, s["name"])
        ws.cell(r, 3, s["year"])
        ws.cell(r, 4, s["weight"])
        for c in range(1, 5):
            ws.cell(r, c).border = _BORDER
        r += 1
    if r > sub_start:
        ws.cell(r, 3, "Сумма весов").font = _BOLD_FONT
        ws.cell(r, 4, f"=SUM(D{sub_start}:D{r-1})").font = _BOLD_FONT
        r += 1

    r += 1
    ws.cell(r, 1, "Сопоставление статей ФЭО с историческими категориями").font = Font(bold=True, size=11)
    r += 1
    m_headers = ("№", "Статья ФЭО", "Тип", "Режим", "Сопоставленная категория", "Уверенность", "Обоснование")
    for c, h in enumerate(m_headers, start=1):
        ws.cell(r, c, h)
    _style_header(ws, r, len(m_headers))
    r += 1
    for it in forecast_data["items"]:
        if it["is_group"]:
            continue
        ws.cell(r, 1, it.get("code") or "")
        ws.cell(r, 2, it["name"])
        ws.cell(r, 3, _TYPE_LABELS.get(it["item_type"], "Прочее"))
        ws.cell(r, 4, _MODE_LABELS.get(it["mode"], it["mode"]))
        ws.cell(r, 5, ", ".join(it.get("matched_category_names") or []) or "—")
        conf = it.get("match_confidence")
        conf_cell = ws.cell(r, 6, round(float(conf), 3) if conf is not None else 0.0)
        conf_cell.number_format = "0.0%"
        ws.cell(r, 7, it.get("match_reason") or "")
        for c in range(1, 8):
            ws.cell(r, c).border = _BORDER
        r += 1

    for c_idx, w in {1: 18, 2: 44, 3: 14, 4: 18, 5: 36, 6: 14, 7: 44}.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w


def build_forecast_excel(forecast_data: Dict[str, Any]) -> bytes:
    """Строит .xlsx файл прогноза расходов (6 листов) и возвращает bytes."""
    wb = Workbook()
    ws_sum = wb.active
    ws_events = wb.create_sheet()
    ws_levels = wb.create_sheet()
    ws1 = wb.create_sheet()
    ws2 = wb.create_sheet()
    ws3 = wb.create_sheet()

    r_all_c, r_all_p = _build_sheet1(ws1, forecast_data)
    cumulative_meta = build_forecast_cumulative_sheets(ws_events, ws_levels, forecast_data)
    build_summary_sheet(ws_sum, forecast_data, r_all_c, r_all_p, cumulative_meta=cumulative_meta)
    _build_sheet2(ws2, forecast_data)
    _build_sheet3(ws3, forecast_data)

    buf = BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()
