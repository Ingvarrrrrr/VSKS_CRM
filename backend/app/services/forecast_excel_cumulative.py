"""Адаптер нарастающих листов («Мероприятия (нараст.)» и «Уровни ФЭО (нараст.)») для Excel прогноза."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from app.services.subsidy_cumulative_data import (
    flatten_preorder,
    prepare_cumulative_tree,
)
from app.services.subsidy_cumulative_excel import (
    _build_sheet2_quarters_feo,
    _build_sheet3_feo_levels,
)

SHEET_FORECAST_EVENTS = "Мероприятия (нараст.)"
SHEET_FORECAST_FEO_LEVELS = "Уровни ФЭО (нараст.)"


def adapt_forecast_items_to_cumulative(
    forecast_data: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Dict[int, List[float]], Dict[int, List[float]]]:
    """Преобразует плоский список items прогноза в входные словари для prepare_cumulative_tree."""
    items = forecast_data.get("items") or []
    exclude_payroll = bool(forecast_data.get("exclude_payroll"))
    parent_ids_set = {
        int(it["parent_id"])
        for it in items
        if it.get("parent_id") is not None
    }

    categories: List[Dict[str, Any]] = []
    contracting_by_cat: Dict[int, List[float]] = {}
    payment_by_cat: Dict[int, List[float]] = {}

    for idx, it in enumerate(items, start=1):
        cid = int(it.get("id") or idx)
        pid_raw = it.get("parent_id")
        pid = int(pid_raw) if pid_raw is not None else None
        has_children = cid in parent_ids_set
        item_type = str(it.get("item_type") or "other")
        excluded = exclude_payroll and not has_children and item_type == "payroll"

        if has_children or excluded:
            plan_val = 0.0
            c_months = [0.0] * 12
            p_months = [0.0] * 12
        else:
            plan_val = float(it.get("annual_plan") or 0.0)
            c_months = [float(x or 0.0) for x in (it.get("contracting_months") or [0.0] * 12)]
            p_months = [float(x or 0.0) for x in (it.get("payment_months") or [0.0] * 12)]

        categories.append({
            "id": cid,
            "parent_id": pid,
            "code": it.get("code") or "",
            "name": str(it.get("name") or f"Статья {cid}"),
            "level": max(1, int(it.get("level") or 1)),
            "annual_plan": plan_val,
            "item_type": item_type,
            "is_payroll": item_type == "payroll",
            "description": str(it.get("match_reason") or ""),
        })
        contracting_by_cat[cid] = c_months
        payment_by_cat[cid] = p_months

    return categories, contracting_by_cat, payment_by_cat


def build_forecast_cumulative_sheets(
    ws_events,
    ws_levels,
    forecast_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Строит листы «Мероприятия (нараст.)» и «Уровни ФЭО (нараст.)» и возвращает метаданные для Сводной."""
    categories, c_by_cat, p_by_cat = adapt_forecast_items_to_cumulative(forecast_data)
    roots, active_types = prepare_cumulative_tree(
        categories,
        c_by_cat,
        p_by_cat,
        values_include_children=False,
    )
    flat_nodes = flatten_preorder(roots)

    forecast_name = str(forecast_data.get("name") or "Прогноз расходов")
    target_year = int(forecast_data.get("target_year") or 2027)

    s2_rows, s2_q_ranges = _build_sheet2_quarters_feo(
        ws_events,
        forecast_name,
        target_year,
        roots,
        flat_nodes,
        sheet_title=SHEET_FORECAST_EVENTS,
        title_prefix="Кварталы по мероприятиям и уровням ФЭО",
    )
    levels_meta = _build_sheet3_feo_levels(
        ws_levels,
        forecast_name,
        target_year,
        flat_nodes,
        active_types,
        s2_rows,
        sheet_title=SHEET_FORECAST_FEO_LEVELS,
        s2_sheet_name=SHEET_FORECAST_EVENTS,
        type_col_header="Тип",
        total_label="ВСЕГО ПО ПРОГНОЗУ",
        title_prefix="Уровни ФЭО и нарастающие показатели прогноза",
    )
    return {
        "sheet_name": SHEET_FORECAST_EVENTS,
        "active_types": active_types,
        "q_ranges": s2_q_ranges,
        "levels_meta": levels_meta,
    }
