"""Лист «База и обоснование» для Excel прогноза расходов."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.services.forecast_excel_summary import (
    _BOLD_FONT,
    _BORDER,
    _PAY_MUTED_FONT,
    _PCT_FMT,
    _MONEY_FMT,
    _REG_FONT,
    _TOTAL_FILL,
    _estimate_text_height,
    style_header,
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


def write_basis_sheet(
    ws,
    forecast_data: Dict[str, Any],
    cumulative_meta: Optional[Dict[str, Any]] = None,
    base_comparison: Optional[Dict[str, Any]] = None,
) -> None:
    """Строит лист «База и обоснование» с базой прошлых лет, Q1–Q4 % и пояснениями."""
    ws.title = "База и обоснование"
    ws.views.sheetView[0].showGridLines = True

    bc = base_comparison or forecast_data.get("base_comparison") or {}
    by_item = bc.get("by_item") or {}
    years_meta = {int(y["subsidy_id"]): y for y in (bc.get("years") or [])}

    levels_meta = (cumulative_meta or {}).get("levels_meta") or {}
    lvl_sheet = levels_meta.get("sheet_name") or "Уровни ФЭО (нараст.)"
    lvl_ref = f"'{lvl_sheet}'"
    node_rows = levels_meta.get("node_rows") or {}
    lvl_all_row = levels_meta.get("all_row")

    ws.cell(1, 1, "Параметры сценария, база прошлых лет и сравнение Q1–Q4 (%)").font = Font(bold=True, size=13)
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
    sub_headers = ("ID", "Субсидия", "Год", "Вес", "База всего, ₽", "Источник базы")
    for c, h in enumerate(sub_headers, start=1):
        ws.cell(r, c, h)
    style_header(ws, r, len(sub_headers))
    r += 1
    sub_start = r
    for s in forecast_data.get("source_subsidies") or []:
        ym = years_meta.get(int(s["id"])) or {}
        ws.cell(r, 1, s["id"])
        ws.cell(r, 2, s["name"])
        ws.cell(r, 3, s["year"])
        ws.cell(r, 4, s["weight"])
        b_cell = ws.cell(r, 5, float(ym.get("total_base") or 0.0))
        b_cell.number_format = _MONEY_FMT
        src_lbl = "Бюджет" if ym.get("base_source") == "budget" else "Факт закупок"
        ws.cell(r, 6, src_lbl if ym else "—")
        for c in range(1, 7):
            ws.cell(r, c).border = _BORDER
        r += 1
    if r > sub_start:
        ws.cell(r, 3, "Сумма весов").font = _BOLD_FONT
        ws.cell(r, 4, f"=SUM(D{sub_start}:D{r-1})").font = _BOLD_FONT
        r += 1

    r += 1
    ws.cell(r, 1, "Сопоставление статей ФЭО с базой прошлых лет и нарастающая динамика Q1–Q4 (%)").font = Font(bold=True, size=11)
    r += 1
    headers = [
        "№", "Статья ФЭО", "Тип", "Режим", "Сопоставленная категория", "Уверенность", "Обоснование",
        "План прогноза (₽)", "База прошлых лет (₽)",
        "Q1 Прогноз Контр. (%)", "Q1 База Контр. (%)", "Q1 Прогноз Оплата (%)", "Q1 База Оплата (%)",
        "Q2 Прогноз Контр. (%)", "Q2 База Контр. (%)", "Q2 Прогноз Оплата (%)", "Q2 База Оплата (%)",
        "Q3 Прогноз Контр. (%)", "Q3 База Контр. (%)", "Q3 Прогноз Оплата (%)", "Q3 База Оплата (%)",
        "Q4 Прогноз Контр. (%)", "Q4 База Контр. (%)", "Q4 Прогноз Оплата (%)", "Q4 База Оплата (%)",
        "Пояснение расчёта",
    ]
    hdr_r = r
    for c, h in enumerate(headers, start=1):
        ws.cell(hdr_r, c, h)
    style_header(ws, hdr_r, len(headers))
    ws.row_dimensions[hdr_r].height = 36
    r += 1
    first_item_r = r

    exclude_payroll = bool(forecast_data.get("exclude_payroll"))
    for it in forecast_data["items"]:
        if it["is_group"]:
            continue
        it_id = int(it["id"])
        comp = by_item.get(str(it_id)) or {}
        lvl_r = node_rows.get(f"cat_{it_id}")
        excluded = exclude_payroll and it["item_type"] == "payroll"

        ws.cell(r, 1, it.get("code") or "")
        ws.cell(r, 2, it["name"])
        ws.cell(r, 3, _TYPE_LABELS.get(it["item_type"], "Прочее"))
        ws.cell(r, 4, _MODE_LABELS.get(it["mode"], it["mode"]))
        ws.cell(r, 5, ", ".join(it.get("matched_category_names") or []) or "—")
        conf = it.get("match_confidence")
        ws.cell(r, 6, round(float(conf), 3) if conf is not None else 0.0)
        ws.cell(r, 7, it.get("match_reason") or "")

        if lvl_r is not None:
            ws.cell(r, 8, f"={lvl_ref}!D{lvl_r}")
        else:
            ws.cell(r, 8, 0.0 if excluded else float(it.get("annual_plan") or 0.0))
        ws.cell(r, 9, float(comp.get("base_annual_amount") or 0.0))

        fq_c = comp.get("forecast_q_contracting_pct") or [0.0] * 4
        fq_p = comp.get("forecast_q_payment_pct") or [0.0] * 4
        bq_c = comp.get("base_q_contracting_pct") or [0.0] * 4
        bq_p = comp.get("base_q_payment_pct") or [0.0] * 4
        for qi in range(4):
            cb = 10 + qi * 4
            if lvl_r is not None:
                c_col = get_column_letter(5 + qi)
                p_col = get_column_letter(9 + qi)
                ws.cell(r, cb, f"=IF(H{r}>0,{lvl_ref}!{c_col}{lvl_r}/H{r},0)")
                ws.cell(r, cb + 2, f"=IF(H{r}>0,{lvl_ref}!{p_col}{lvl_r}/H{r},0)")
            else:
                ws.cell(r, cb, float(fq_c[qi]) / 100.0)
                ws.cell(r, cb + 2, float(fq_p[qi]) / 100.0)
            ws.cell(r, cb + 1, float(bq_c[qi]) / 100.0)
            ws.cell(r, cb + 3, float(bq_p[qi]) / 100.0)

        expl_txt = str(comp.get("explanation") or it.get("match_reason") or "")
        ws.cell(r, 26, expl_txt)
        ws.row_dimensions[r].height = _estimate_text_height(expl_txt, 54, 22.0)

        for c in range(1, 27):
            cell = ws.cell(r, c)
            cell.border = _BORDER
            cell.font = _REG_FONT
            if c in (2, 5, 7, 26):
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            elif c == 6 or (10 <= c <= 25):
                cell.number_format = _PCT_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c in (8, 9):
                cell.number_format = _MONEY_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")
        r += 1

    last_item_r = r - 1
    if last_item_r >= first_item_r:
        tot_r = r
        ws.cell(tot_r, 2, "ИТОГО ПО ПРОГНОЗУ")
        ws.cell(tot_r, 8, f"=SUM(H{first_item_r}:H{last_item_r})")
        ws.cell(tot_r, 9, f"=SUM(I{first_item_r}:I{last_item_r})")
        period_q = {int(row["quarter"]): row for row in (bc.get("periods_cumulative") or []) if row.get("is_quarter")}
        for qi in range(4):
            cb = 10 + qi * 4
            if lvl_all_row:
                c_col = get_column_letter(5 + qi)
                p_col = get_column_letter(9 + qi)
                ws.cell(tot_r, cb, f"=IF(H{tot_r}>0,{lvl_ref}!{c_col}{lvl_all_row}/H{tot_r},0)")
                ws.cell(tot_r, cb + 2, f"=IF(H{tot_r}>0,{lvl_ref}!{p_col}{lvl_all_row}/H{tot_r},0)")
            pq = period_q.get(qi + 1) or {}
            ws.cell(tot_r, cb + 1, float(pq.get("base_avg_contracting_pct") or 0.0) / 100.0)
            ws.cell(tot_r, cb + 3, float(pq.get("base_avg_payment_pct") or 0.0) / 100.0)
        ws.row_dimensions[tot_r].height = 24
        for c in range(1, 27):
            cell = ws.cell(tot_r, c)
            cell.border = _BORDER
            cell.fill = _TOTAL_FILL
            cell.font = _BOLD_FONT
            if c in (8, 9):
                cell.number_format = _MONEY_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif 10 <= c <= 25:
                cell.number_format = _PCT_FMT
                cell.alignment = Alignment(horizontal="right", vertical="center")

    widths = {1: 12, 2: 44, 3: 13, 4: 18, 5: 34, 6: 13, 7: 40, 8: 18, 9: 18, 26: 54}
    for c in range(10, 26):
        widths[c] = 15
    for c_idx, w in widths.items():
        ws.column_dimensions[get_column_letter(c_idx)].width = w
    if last_item_r >= first_item_r:
        ws.auto_filter.ref = f"A{hdr_r}:Z{last_item_r}"
    ws.freeze_panes = f"C{first_item_r}"
