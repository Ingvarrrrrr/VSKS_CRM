"""Программная генерация русских пояснений для сравнения прогноза с базой прошлых лет."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.models.budget_forecast import BudgetForecastItem
from app.services.forecast_history import HistoricalProfileData


def fmt_pct(val: float) -> str:
    return f"{val:.1f}".replace(".", ",")


def fmt_money(val: float) -> str:
    return f"{val:,.0f}".replace(",", " ")


def short_name(name: str, max_len: int = 38) -> str:
    clean = " ".join((name or "").split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _cat_status_tag(
    cid: int,
    history: HistoricalProfileData,
    matched_plan_by_cat: Dict[int, float],
    matched_cids: set[int],
) -> str:
    if cid in matched_cids:
        return "" if matched_plan_by_cat.get(cid, 0.0) > 0 else " (0 ₽ в плане)"
    meta = history.category_meta.get(cid) or {}
    pid = meta.get("parent_id")
    while pid is not None:
        if pid in matched_cids:
            return "" if matched_plan_by_cat.get(pid, 0.0) > 0 else " (0 ₽ в плане)"
        pid = (history.category_meta.get(pid) or {}).get("parent_id")
    return " (нет в новом плане)"


def _top_base_drivers(
    sub_data_list: List[Dict[str, Any]],
    history: HistoricalProfileData,
    m_idx: int,
    kind: str,  # "c" | "p"
    item_type_filter: Optional[str],
    matched_plan_by_cat: Dict[int, float],
    matched_cids: set[int],
) -> str:
    if not sub_data_list:
        return ""
    weighted_shares: Dict[int, float] = {}
    w_total = sum(sd["weight"] for sd in sub_data_list if sd["total_base"] > 0)
    if w_total <= 0:
        return ""

    for sd in sub_data_list:
        if item_type_filter == "goods":
            denom = sd["goods_base"]
        elif item_type_filter == "services":
            denom = sd["services_base"]
        else:
            denom = sd["total_base"]
        if denom <= 0:
            continue
        cat_map = sd["direct_c"] if kind == "c" else sd["direct_p"]
        for cid, arr in cat_map.items():
            cum_val = sum(float(arr[k]) for k in range(m_idx + 1))
            if cum_val <= 0:
                continue
            weight_mult = 1.0
            if item_type_filter in ("goods", "services"):
                ct = history.category_types.get(cid) or history.category_meta.get(cid, {}).get("item_type") or "other"
                t_amt = (history.cat_type_amounts_by_sub.get(sd["sid"], {}).get(cid) or {})
                g_a, s_a = float(t_amt.get("goods") or 0.0), float(t_amt.get("services") or 0.0)
                if g_a + s_a > 0:
                    weight_mult = (g_a if item_type_filter == "goods" else s_a) / (g_a + s_a)
                elif ct != item_type_filter:
                    weight_mult = 0.0
                if weight_mult <= 0:
                    continue
            pct_contrib = (cum_val * weight_mult / denom * 100.0) * (sd["weight"] / w_total)
            weighted_shares[cid] = weighted_shares.get(cid, 0.0) + pct_contrib

    if not weighted_shares:
        return "нет трат"

    top3 = sorted(weighted_shares.items(), key=lambda kv: kv[1], reverse=True)[:3]
    parts: List[str] = []
    for cid, share_pct in top3:
        name = (history.category_meta.get(cid) or {}).get("name") or f"Категория {cid}"
        tag = _cat_status_tag(cid, history, matched_plan_by_cat, matched_cids)
        parts.append(f"{short_name(name)} {fmt_pct(share_pct)}%{tag}")
    return ", ".join(parts)


def _top_forecast_drivers(
    driver_entries: List[Tuple[BudgetForecastItem, List[float], List[float]]],
    annual_plan: float,
    m_idx: int,
    kind: str,  # "c" | "p"
) -> str:
    if annual_plan <= 0:
        return "план 0 ₽"
    contribs: List[Tuple[float, BudgetForecastItem]] = []
    for it, c_arr, p_arr in driver_entries:
        arr = c_arr if kind == "c" else p_arr
        cum_val = sum(float(arr[k]) for k in range(m_idx + 1)) if arr else 0.0
        if cum_val > 0.005:
            contribs.append((cum_val / annual_plan * 100.0, it))
    if not contribs:
        return "нет трат"
    contribs.sort(key=lambda x: x[0], reverse=True)
    parts = []
    for pct_val, it in contribs[:3]:
        pfx = f"{it.code} " if it.code else ""
        parts.append(f"{pfx}{short_name(it.name)} {fmt_pct(pct_val)}%")
    return ", ".join(parts)


def compose_period_explanation(
    target_year: int,
    sub_data_list: List[Dict[str, Any]],
    history: Optional[HistoricalProfileData],
    driver_entries: List[Tuple[BudgetForecastItem, List[float], List[float]]],
    annual_plan: float,
    m_idx: int,
    item_type_filter: Optional[str],
    base_c_pct: float,
    base_p_pct: float,
    f_c_pct: float,
    f_p_pct: float,
    matched_plan_by_cat: Dict[int, float],
    matched_cids: set[int],
    mixed_note: str = "",
) -> str:
    """Формирует понятное русское пояснение для периода/квартала."""
    years_lbl = "–".join(sorted({str(sd["year"]) for sd in sub_data_list})) if sub_data_list else ""
    f_top_c = _top_forecast_drivers(driver_entries, annual_plan, m_idx, "c")
    f_top_p = _top_forecast_drivers(driver_entries, annual_plan, m_idx, "p")

    if not sub_data_list or history is None:
        if abs(f_c_pct - f_p_pct) < 0.05:
            return f"Прогноз {target_year} ({fmt_pct(f_c_pct)}%): {f_top_c}.{mixed_note}"
        return (
            f"Контр. — Прогноз {target_year} ({fmt_pct(f_c_pct)}%): {f_top_c}. "
            f"Оплата — Прогноз ({fmt_pct(f_p_pct)}%): {f_top_p}.{mixed_note}"
        )

    b_top_c = _top_base_drivers(sub_data_list, history, m_idx, "c", item_type_filter, matched_plan_by_cat, matched_cids)
    b_top_p = _top_base_drivers(sub_data_list, history, m_idx, "p", item_type_filter, matched_plan_by_cat, matched_cids)

    c_part = f"База {years_lbl} ({fmt_pct(base_c_pct)}%): {b_top_c}. Прогноз {target_year} ({fmt_pct(f_c_pct)}%): {f_top_c}.{mixed_note}"
    if abs(base_c_pct - base_p_pct) < 0.1 and abs(f_c_pct - f_p_pct) < 0.1 and b_top_c == b_top_p and f_top_c == f_top_p:
        return c_part
    p_part = f"Оплата — База ({fmt_pct(base_p_pct)}%): {b_top_p}. Прогноз ({fmt_pct(f_p_pct)}%): {f_top_p}."
    return f"{c_part} {p_part}"
