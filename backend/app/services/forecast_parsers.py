"""Парсеры трёх точек входа для «Прогноза расходов»:
  1. parse_fadm_excel(content, target_year) — многолистовой ФЭО ФАДМ (+ Приложения 2, 3, 4...)
  2. parse_crm_feo_excel(content) — стандартный Excel ФЭО формы VSKS_CRM (re-export)
  3. load_subsidy_feo_items(db, subsidy_id) — дерево FeoCategory/FeoPlannedItem (re-export)
"""
from __future__ import annotations

import re
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook

from app.services.forecast_parsers_crm import (
    clean_str as _clean_str,
    load_subsidy_feo_items,  # noqa: F401
    parse_crm_feo_excel,     # noqa: F401
    recompute_group_totals as _recompute_group_totals,
    to_float as _to_float,
)
from app.services.semantic_embedder import classify_feo_item

_APPENDIX_NUM_RE = re.compile(r"приложени[еияю]\s*(?:№\s*)?(\d+)", re.IGNORECASE)
_FORMULA_SHEET_RE = re.compile(r"'?([^'!]+)'?![A-Z]+\d+", re.IGNORECASE)
_YEAR_CELL_RE = re.compile(r"^\s*(20\d{2})\s*(?:год|г\.?)?\s*$", re.IGNORECASE)


def _detect_year_blocks(ws) -> Dict[int, Tuple[Optional[int], Optional[int], int]]:
    """Находит блоки колонок по годам: {year: (qty_col, price_col, total_col)} (0-based)."""
    year_positions: List[Tuple[int, int]] = []
    max_r = min(ws.max_row or 1, 8)
    max_c = min(ws.max_column or 1, 30)

    for r in range(1, max_r + 1):
        for c in range(1, max_c + 1):
            v = ws.cell(r, c).value
            if v is None:
                continue
            m = _YEAR_CELL_RE.match(str(v))
            if m:
                yr = int(m.group(1))
                if 2020 <= yr <= 2050 and not any(y == yr for y, _ in year_positions):
                    year_positions.append((yr, c - 1))

    year_positions.sort(key=lambda x: x[1])
    blocks: Dict[int, Tuple[Optional[int], Optional[int], int]] = {}
    if not year_positions:
        return blocks

    header_row = None
    for r in range(1, max_r + 1):
        row_txt = " ".join(_clean_str(ws.cell(r, c).value).lower() for c in range(1, max_c + 1))
        if "направления расходов" in row_txt or "расчетный объем расходов" in row_txt:
            header_row = r
            break

    for idx, (yr, start_col) in enumerate(year_positions):
        end_col = year_positions[idx + 1][1] if idx + 1 < len(year_positions) else max_c
        qty_col: Optional[int] = None
        price_col: Optional[int] = None
        total_col: Optional[int] = None
        if header_row is not None:
            for c0 in range(start_col, end_col):
                h = _clean_str(ws.cell(header_row, c0 + 1).value).lower()
                if "количество" in h:
                    qty_col = c0
                elif "стоимость за единицу" in h or "стоимость" in h:
                    price_col = c0
                elif "объем расходов" in h or "сумма" in h or "итого" in h:
                    total_col = c0
        if total_col is None:
            total_col = min(end_col - 1, start_col + 2)
        blocks[yr] = (qty_col, price_col, total_col)
    return blocks


def _detect_thousand_multiplier(ws) -> Tuple[float, str]:
    max_r = min(ws.max_row or 1, 8)
    max_c = min(ws.max_column or 1, 25)
    for r in range(1, max_r + 1):
        for c in range(1, max_c + 1):
            v = _clean_str(ws.cell(r, c).value).lower()
            if "тыс." in v or "тыс руб" in v or "(тыс" in v:
                return 1000.0, "thousand_rub"
    return 1.0, "rub"


def _find_table_cols(ws) -> Tuple[int, int, int, Optional[int], Optional[int], Optional[int]]:
    """Возвращает (header_row_1b, code_col, name_col, method_col, unit_col, note_col) 0-based."""
    max_r = min(ws.max_row or 1, 12)
    max_c = min(ws.max_column or 1, 30)
    for r in range(1, max_r + 1):
        headers = [_clean_str(ws.cell(r, c).value).lower() for c in range(1, max_c + 1)]
        name_col = next((i for i, h in enumerate(headers) if "направления расходов" in h or "наименование" in h), None)
        if name_col is not None:
            code_col = next((i for i, h in enumerate(headers) if "№" in h), 0)
            method_col = next((i for i, h in enumerate(headers) if "методика" in h), None)
            unit_col = next((i for i, h in enumerate(headers) if "ед" in h and "измер" in h), None)
            note_col = next((i for i, h in enumerate(headers) if "примечан" in h), None)
            return r, code_col, name_col, method_col, unit_col, note_col
    return 3, 0, 1, 2, 3, None


def _find_data_start_row(ws, header_row_1b: int, name_col_0b: int) -> int:
    r = header_row_1b + 1
    if r <= (ws.max_row or 0):
        v0 = _clean_str(ws.cell(r, 1).value)
        v1 = _clean_str(ws.cell(r, name_col_0b + 1).value)
        if v0 == "1" and v1 == "2":
            r += 1
    return r


def _parse_appendix_sheet(ws, target_year: int) -> Tuple[str, List[Dict[str, Any]], List[str]]:
    """Парсит лист «Приложение N». Возвращает (title_hint, rows, warnings)."""
    title_parts = []
    for r in range(1, min(4, (ws.max_row or 1) + 1)):
        t = _clean_str(ws.cell(r, 1).value)
        if t and not t.lower().startswith("приложение"):
            title_parts.append(t)
    title_hint = " ".join(title_parts).strip()

    year_blocks = _detect_year_blocks(ws)
    if not year_blocks:
        return title_hint, [], [f"Лист «{ws.title}»: не найдены колонки годов"]
    chosen_year = target_year if target_year in year_blocks else sorted(year_blocks)[0]
    qty_col, price_col, total_col = year_blocks[chosen_year]
    mult, _ = _detect_thousand_multiplier(ws)
    header_r, code_col, name_col, method_col, unit_col, note_col = _find_table_cols(ws)
    start_r = _find_data_start_row(ws, header_r, name_col)

    items: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for r in range(start_r, (ws.max_row or 0) + 1):
        code = _clean_str(ws.cell(r, code_col + 1).value)
        name = _clean_str(ws.cell(r, name_col + 1).value)
        if not name and not code:
            continue
        if code.lower().startswith("итого") or name.lower().startswith("итого") or name.lower() == "всего":
            break
        if not name:
            continue
        method = _clean_str(ws.cell(r, method_col + 1).value) if method_col is not None else ""
        unit = _clean_str(ws.cell(r, unit_col + 1).value) if unit_col is not None else ""
        note = _clean_str(ws.cell(r, note_col + 1).value) if note_col is not None else ""

        total_raw, err_tot = _to_float(ws.cell(r, total_col + 1).value)
        qty_raw, _ = _to_float(ws.cell(r, qty_col + 1).value) if qty_col is not None else (0.0, False)
        price_raw, _ = _to_float(ws.cell(r, price_col + 1).value) if price_col is not None else (0.0, False)
        if err_tot:
            warnings.append(f"Лист «{ws.title}», строка «{name}»: ошибка формулы, подставлено 0")

        amount_rub = round(total_raw * mult, 2)
        if amount_rub == 0 and qty_raw > 0 and price_raw > 0 and not err_tot:
            amount_rub = round(qty_raw * price_raw * mult, 2)

        item_type, default_mode = classify_feo_item(name, note, method)
        items.append({
            "code": code or None,
            "name": name,
            "method": method,
            "unit": unit or None,
            "quantity": qty_raw or None,
            "unit_price": round(price_raw * mult, 2) if price_raw else None,
            "annual_plan": amount_rub,
            "raw_note": note or None,
            "item_type": item_type,
            "default_mode": default_mode,
            "source_sheet": ws.title,
        })
    return title_hint, items, warnings


def _match_appendix_for_row(
    row_formulas: List[str],
    note: str,
    name: str,
    appendices: Dict[str, Tuple[str, List[Dict[str, Any]]]],
) -> Optional[str]:
    """Определяет имя листа Приложения для строки ФЭО."""
    for f_txt in row_formulas:
        if f_txt and f_txt.startswith("="):
            m = _FORMULA_SHEET_RE.search(f_txt)
            if m and m.group(1) in appendices:
                return m.group(1)

    m_note = _APPENDIX_NUM_RE.search(note or "")
    if m_note:
        num = m_note.group(1)
        for s_name in appendices:
            m_s = _APPENDIX_NUM_RE.search(s_name)
            if m_s and m_s.group(1) == num:
                return s_name

    name_l = (name or "").lower()
    for s_name, (title_hint, _) in appendices.items():
        if not title_hint:
            continue
        hint_l = title_hint.lower()
        if len(hint_l) >= 18 and (hint_l[:25] in name_l or name_l[:25] in hint_l):
            return s_name
    return None


def parse_fadm_excel(content: bytes, target_year: Optional[int] = None) -> Dict[str, Any]:
    """Парсит многолистовой Excel формата ФАДМ (+ Приложение 2/3/4...)."""
    wb_val = load_workbook(BytesIO(content), data_only=True)
    wb_frm = load_workbook(BytesIO(content), data_only=False)
    try:
        main_name = next((s for s in wb_val.sheetnames if s.strip().lower() == "фэо"), None)
        if not main_name:
            main_name = next(
                (s for s in wb_val.sheetnames if "фэо" in s.lower() and "титул" not in s.lower()),
                wb_val.sheetnames[0],
            )
        ws_main = wb_val[main_name]
        ws_frm = wb_frm[main_name]

        year_blocks = _detect_year_blocks(ws_main)
        if not year_blocks:
            raise ValueError("На листе ФЭО не найдены колонки годов (например, «2027 год»)")
        warnings: List[str] = []
        if target_year is not None and target_year in year_blocks:
            chosen_year = target_year
        else:
            chosen_year = sorted(year_blocks)[0]
            if target_year is not None:
                warnings.append(f"Год {target_year} не найден в файле ФАДМ — выбран {chosen_year} год")

        qty_col, price_col, total_col = year_blocks[chosen_year]
        mult, currency_unit = _detect_thousand_multiplier(ws_main)
        header_r, code_col, name_col, method_col, unit_col, note_col = _find_table_cols(ws_main)
        start_r = _find_data_start_row(ws_main, header_r, name_col)

        appendices: Dict[str, Tuple[str, List[Dict[str, Any]]]] = {}
        for s_name in wb_val.sheetnames:
            if s_name != main_name and "приложени" in s_name.lower():
                t_hint, app_items, app_warns = _parse_appendix_sheet(wb_val[s_name], chosen_year)
                appendices[s_name] = (t_hint, app_items)
                warnings.extend(app_warns)

        parsed_items: List[Dict[str, Any]] = []
        by_code: Dict[str, Dict[str, Any]] = {}
        sort_counter = 0

        for r in range(start_r, (ws_main.max_row or 0) + 1):
            code = _clean_str(ws_main.cell(r, code_col + 1).value)
            name = _clean_str(ws_main.cell(r, name_col + 1).value)
            if not name:
                continue
            if name.lower().startswith("итого") or name.lower() == "всего":
                break

            method = _clean_str(ws_main.cell(r, method_col + 1).value) if method_col is not None else ""
            unit = _clean_str(ws_main.cell(r, unit_col + 1).value) if unit_col is not None else ""
            note = _clean_str(ws_main.cell(r, note_col + 1).value) if note_col is not None else ""

            tot_raw, err_tot = _to_float(ws_main.cell(r, total_col + 1).value)
            qty_raw, err_qty = _to_float(ws_main.cell(r, qty_col + 1).value) if qty_col is not None else (0.0, False)
            prc_raw, err_prc = _to_float(ws_main.cell(r, price_col + 1).value) if price_col is not None else (0.0, False)
            if err_tot or err_qty or err_prc:
                warnings.append(f"Строка {code or r} «{name}»: обнаружен #REF!/ошибка формулы — принято 0 ₽")

            amount_rub = round(tot_raw * mult, 2)
            row_formulas = [
                str(ws_frm.cell(r, c).value or "")
                for c in range(1, (ws_frm.max_column or 1) + 1)
            ]

            parent_temp_id: Optional[str] = None
            level = 1
            if "." in code:
                parent_code = code.rsplit(".", 1)[0]
                if parent_code in by_code:
                    parent_node = by_code[parent_code]
                    parent_node["is_group"] = True
                    parent_temp_id = parent_node["temp_id"]
                    level = parent_node["level"] + 1

            sort_counter += 1
            temp_id = f"fadm_{sort_counter}"
            item_type, default_mode = classify_feo_item(name, note, method)
            node: Dict[str, Any] = {
                "temp_id": temp_id,
                "parent_temp_id": parent_temp_id,
                "sort_order": sort_counter,
                "code": code or None,
                "name": name,
                "level": level,
                "is_group": False,
                "item_type": item_type,
                "default_mode": default_mode,
                "annual_plan": amount_rub,
                "raw_note": note or None,
                "unit": unit or None,
                "quantity": qty_raw or None,
                "unit_price": round(prc_raw * mult, 2) if prc_raw else None,
                "source_sheet": main_name,
            }
            parsed_items.append(node)
            if code:
                by_code[code] = node

            app_sheet = _match_appendix_for_row(row_formulas, note, name, appendices)
            if app_sheet and appendices[app_sheet][1]:
                _, app_rows = appendices[app_sheet]
                node["is_group"] = True
                app_sum = round(sum(it["annual_plan"] for it in app_rows), 2)
                for idx, sub in enumerate(app_rows, start=1):
                    sort_counter += 1
                    sub_code = f"{code}.{sub['code'] or idx}" if code else str(idx)
                    parsed_items.append({
                        "temp_id": f"fadm_{sort_counter}",
                        "parent_temp_id": temp_id,
                        "sort_order": sort_counter,
                        "code": sub_code,
                        "name": sub["name"],
                        "level": level + 1,
                        "is_group": False,
                        "item_type": sub["item_type"],
                        "default_mode": sub["default_mode"],
                        "annual_plan": sub["annual_plan"],
                        "raw_note": sub.get("raw_note") or f"Из {app_sheet}",
                        "unit": sub.get("unit"),
                        "quantity": sub.get("quantity"),
                        "unit_price": sub.get("unit_price"),
                        "source_sheet": app_sheet,
                    })
                if amount_rub > app_sum + 1.0:
                    diff = round(amount_rub - app_sum, 2)
                    sort_counter += 1
                    warnings.append(
                        f"Пункт {code} «{name}»: в «{app_sheet}» для {chosen_year} г. детализировано "
                        f"{app_sum:,.0f} ₽ из {amount_rub:,.0f} ₽ — добавлен остаток {diff:,.0f} ₽"
                    )
                    parsed_items.append({
                        "temp_id": f"fadm_{sort_counter}",
                        "parent_temp_id": temp_id,
                        "sort_order": sort_counter,
                        "code": f"{code}.ост" if code else None,
                        "name": f"Недетализированная сумма по своду ({app_sheet})",
                        "level": level + 1,
                        "is_group": False,
                        "item_type": item_type,
                        "default_mode": default_mode,
                        "annual_plan": diff,
                        "raw_note": f"Сумма по ФЭО ({amount_rub:,.2f}) сверх детализации {app_sheet}",
                        "unit": None,
                        "quantity": None,
                        "unit_price": None,
                        "source_sheet": main_name,
                    })

        _recompute_group_totals(parsed_items)
        total_plan = round(sum(it["annual_plan"] for it in parsed_items if not it["is_group"]), 2)
        sheets_used = list(dict.fromkeys(it["source_sheet"] for it in parsed_items if it.get("source_sheet")))
        return {
            "source_type": "fadm_excel",
            "target_year": chosen_year,
            "detected_years": sorted(year_blocks),
            "detected_currency_unit": currency_unit,
            "unit_multiplier": mult,
            "sheets_used": sheets_used,
            "items_count": len(parsed_items),
            "total_amount": total_plan,
            "preview_items": parsed_items,
            "items": parsed_items,
            "total_annual_plan": total_plan,
            "warnings": warnings,
        }
    finally:
        wb_val.close()
        wb_frm.close()
