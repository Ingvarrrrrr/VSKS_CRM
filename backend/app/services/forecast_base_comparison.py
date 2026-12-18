"""Расчёт сравнительного анализа прогноза с базой прошлых лет и программных пояснений."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.models.budget_forecast import BudgetForecast, BudgetForecastItem
from app.services.forecast_explanations import compose_period_explanation, fmt_money, fmt_pct, short_name
from app.services.forecast_history import HistoricalProfileData, get_category_type_split

MONTH_NAMES_RU = (
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
_TYPE_LABELS = {
    "goods": "Товары",
    "services": "Услуги",
    "total": "Итого",
}


def _round2(v: float) -> float:
    return round(float(v), 2)


def _pct(num: float, denom: float) -> float:
    if denom <= 0:
        return 0.0
    return round(float(num) / float(denom) * 100.0, 2)


def _cum12(arr: List[float]) -> List[float]:
    acc = 0.0
    out: List[float] = []
    for i in range(12):
        acc += float(arr[i] if i < len(arr) else 0.0)
        out.append(_round2(acc))
    return out


def _sub_year_keys(subsidies: List[Dict[str, Any]]) -> Dict[int, str]:
    counts: Dict[int, int] = {}
    for s in subsidies:
        yr = int(s["year"])
        counts[yr] = counts.get(yr, 0) + 1
    out: Dict[int, str] = {}
    for s in subsidies:
        sid = int(s["id"])
        yr = int(s["year"])
        out[sid] = str(yr) if counts.get(yr, 0) <= 1 else f"{yr} (#{sid})"
    return out


def _fallback_direct_cat_map(
    cat_map: Dict[int, List[float]],
    category_meta: Dict[int, Dict[str, Any]],
) -> Dict[int, List[float]]:
    """Исключает родительские категории с детьми при отсутствии direct_* в тестах."""
    parent_ids = {
        meta.get("parent_id")
        for cid, meta in category_meta.items()
        if cid in cat_map and meta.get("parent_id") is not None
    }
    if not parent_ids:
        return cat_map
    return {cid: arr for cid, arr in cat_map.items() if cid not in parent_ids}


def _extract_sub_base_data(
    history: HistoricalProfileData,
    sub: Dict[str, Any],
) -> Dict[str, Any]:
    sid = int(sub["id"])
    direct_c = history.direct_contracting_by_sub_cat.get(sid)
    if direct_c is None:
        direct_c = _fallback_direct_cat_map(
            history.contracting_by_sub_cat.get(sid, {}), history.category_meta
        )
    direct_p = history.direct_payment_by_sub_cat.get(sid)
    if direct_p is None:
        direct_p = _fallback_direct_cat_map(
            history.payment_by_sub_cat.get(sid, {}), history.category_meta
        )

    type_c = history.type_contracting_by_sub.get(sid)
    type_p = history.type_payment_by_sub.get(sid)
    if type_c is None:
        type_c = {"goods": [0.0] * 12, "services": [0.0] * 12, "payroll": [0.0] * 12, "other": [0.0] * 12}
        for cid, arr in direct_c.items():
            tk = history.category_types.get(cid) or history.category_meta.get(cid, {}).get("item_type") or "other"
            bucket = type_c.setdefault(tk, [0.0] * 12)
            for m in range(12):
                bucket[m] += float(arr[m])
    if type_p is None:
        type_p = {"goods": [0.0] * 12, "services": [0.0] * 12, "payroll": [0.0] * 12, "other": [0.0] * 12}
        for cid, arr in direct_p.items():
            tk = history.category_types.get(cid) or history.category_meta.get(cid, {}).get("item_type") or "other"
            bucket = type_p.setdefault(tk, [0.0] * 12)
            for m in range(12):
                bucket[m] += float(arr[m])

    total_c12 = [sum(float(arr[m]) for arr in direct_c.values()) for m in range(12)]
    total_p12 = [sum(float(arr[m]) for arr in direct_p.values()) for m in range(12)]
    total_c_fact = sum(total_c12)
    total_p_fact = sum(total_p12)

    sub_budget = float(history.subsidy_budgets.get(sid, sub.get("budget") or 0.0) or 0.0)
    if sub_budget > 0:
        total_base = _round2(sub_budget)
        base_source = "budget"
    else:
        total_base = _round2(max(total_c_fact, total_p_fact))
        base_source = "fact"

    tb = history.type_budgets_by_sub.get(sid, {})
    goods_c12 = list(type_c.get("goods") or [0.0] * 12)
    goods_p12 = list(type_p.get("goods") or [0.0] * 12)
    serv_c12 = list(type_c.get("services") or [0.0] * 12)
    serv_p12 = list(type_p.get("services") or [0.0] * 12)

    goods_base = _round2(tb["goods"]) if tb.get("goods", 0.0) > 0 else _round2(max(sum(goods_c12), sum(goods_p12)))
    services_base = _round2(tb["services"]) if tb.get("services", 0.0) > 0 else _round2(max(sum(serv_c12), sum(serv_p12)))

    return {
        "sid": sid,
        "year": int(sub["year"]),
        "name": sub["name"],
        "weight": float(sub.get("weight") or 1.0),
        "base_source": base_source,
        "total_base": total_base,
        "goods_base": goods_base,
        "services_base": services_base,
        "direct_c": direct_c,
        "direct_p": direct_p,
        "total_c_cum": _cum12(total_c12),
        "total_p_cum": _cum12(total_p12),
        "goods_c_cum": _cum12(goods_c12),
        "goods_p_cum": _cum12(goods_p12),
        "services_c_cum": _cum12(serv_c12),
        "services_p_cum": _cum12(serv_p12),
    }


def _weighted_avg_pct(pairs: List[Tuple[float, float, float]]) -> float:
    """pairs = [(weight, pct_val, denom), ...]."""
    valid = [(w, p) for w, p, d in pairs if d > 0 and w > 0]
    if not valid:
        return 0.0
    w_sum = sum(w for w, _ in valid)
    return round(sum(w * p for w, p in valid) / w_sum, 2) if w_sum > 0 else 0.0


def _build_item_comparisons(
    active_leaves: List[BudgetForecastItem],
    all_leaves: List[BudgetForecastItem],
    exclude_payroll: bool,
    history: Optional[HistoricalProfileData],
    sub_data_list: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for it in all_leaves:
        plan = float(it.annual_plan or 0.0)
        excluded = exclude_payroll and it.item_type == "payroll"
        c_m = [0.0] * 12 if excluded else [float(x) for x in (it.contracting_months or [0.0] * 12)]
        p_m = [0.0] * 12 if excluded else [float(x) for x in (it.payment_months or [0.0] * 12)]
        c_cum = _cum12(c_m)
        p_cum = _cum12(p_m)
        fq_c = [_pct(c_cum[q * 3 - 1], plan) for q in range(1, 5)]
        fq_p = [_pct(p_cum[q * 3 - 1], plan) for q in range(1, 5)]

        base_annual = 0.0
        bq_c = [0.0, 0.0, 0.0, 0.0]
        bq_p = [0.0, 0.0, 0.0, 0.0]
        mcids = [int(x) for x in (it.matched_category_ids or [])]

        shift_note = ""
        if not excluded and mcids and history is not None and sub_data_list:
            selected_names = {
                history.category_meta[cid]["name"].lower().strip()
                for cid in mcids
                if cid in history.category_meta
            }
            year_c_q_pairs: List[List[Tuple[float, float, float]]] = [[] for _ in range(4)]
            year_p_q_pairs: List[List[Tuple[float, float, float]]] = [[] for _ in range(4)]
            base_amts: List[Tuple[float, float]] = []

            raw_c_sum = [0.0] * 12
            raw_p_sum = [0.0] * 12
            for sd in sub_data_list:
                sid = sd["sid"]
                c_map = history.contracting_by_sub_cat.get(sid, {})
                p_map = history.payment_by_sub_cat.get(sid, {})
                matched_here: List[int] = [cid for cid in mcids if (history.category_meta.get(cid) or {}).get("subsidy_id") == sid]
                if not matched_here and selected_names:
                    matched_here = [
                        cid for cid, meta in history.category_meta.items()
                        if meta.get("subsidy_id") == sid and meta.get("name", "").lower().strip() in selected_names
                    ]
                if not matched_here:
                    continue

                cat_c12 = [sum(float(c_map.get(cid, [0.0] * 12)[m]) for cid in matched_here) for m in range(12)]
                cat_p12 = [sum(float(p_map.get(cid, [0.0] * 12)[m]) for cid in matched_here) for m in range(12)]
                cat_b = sum(float(history.category_budgets.get(cid, 0.0) or 0.0) for cid in matched_here)
                denom = cat_b if cat_b > 0 else max(sum(cat_c12), sum(cat_p12), 0.0)
                if denom > 0:
                    base_amts.append((sd["weight"], denom))
                    cc = _cum12(cat_c12)
                    cp = _cum12(cat_p12)
                    for qi in range(4):
                        idx = (qi + 1) * 3 - 1
                        year_c_q_pairs[qi].append((sd["weight"], _pct(cc[idx], denom), denom))
                        year_p_q_pairs[qi].append((sd["weight"], _pct(cp[idx], denom), denom))
                    for m in range(12):
                        raw_c_sum[m] += cat_c12[m]
                        raw_p_sum[m] += cat_p12[m]

            if base_amts:
                w_s = sum(w for w, _ in base_amts)
                base_annual = _round2(sum(w * a for w, a in base_amts) / w_s) if w_s > 0 else 0.0
                bq_c = [_weighted_avg_pct(year_c_q_pairs[qi]) for qi in range(4)]
                bq_p = [_weighted_avg_pct(year_p_q_pairs[qi]) for qi in range(4)]

            # Проверяем, срабатывал ли сдвиг контрактации на более ранние месяцы для контр >= опл
            if it.mode == "history" and sum(raw_c_sum) > 0 and sum(raw_p_sum) > 0:
                rc_tot, rp_tot = sum(raw_c_sum), sum(raw_p_sum)
                acc_rc, acc_rp = 0.0, 0.0
                for m in range(12):
                    acc_rc += raw_c_sum[m] / rc_tot
                    acc_rp += raw_p_sum[m] / rp_tot
                    if acc_rp > acc_rc + 1e-3:
                        shift_note = " Сработало правило контр. >= опл.: контрактация сдвинута на более ранние месяцы."
                        break

        split_note = ""
        if not excluded and mcids:
            g_sh, s_sh = get_category_type_split(history, mcids, it.item_type)
            if g_sh > 0.01 and s_sh > 0.01:
                g_pct_i = round(g_sh * 100)
                s_pct_i = 100 - g_pct_i
                split_note = f" Факт. состав базы: Товары {g_pct_i}% / Услуги {s_pct_i}%."

        if excluded:
            expl = "Исключено из расчёта прогноза (ФОТ)."
        elif mcids and base_annual > 0:
            m_names = ", ".join(it.matched_category_names or []) or f"ID {mcids[0]}"
            q_str_c = "/".join(f"{fmt_pct(v)}%" for v in bq_c)
            q_str_p = "/".join(f"{fmt_pct(v)}%" for v in bq_p)
            expl = (
                f"Сопоставлено с «{m_names}» (база {fmt_money(base_annual)} ₽). "
                f"Профиль базы Q1–Q4: контр. [{q_str_c}], оплата [{q_str_p}].{shift_note}{split_note}"
            )
        else:
            expl = f"{it.match_reason or 'Равномерно по 1/12'}{split_note}"

        out[str(it.id)] = {
            "item_id": it.id,
            "base_annual_amount": base_annual,
            "forecast_q_contracting_pct": fq_c,
            "forecast_q_payment_pct": fq_p,
            "base_q_contracting_pct": bq_c,
            "base_q_payment_pct": bq_p,
            "explanation": expl,
        }
    return out


def build_base_comparison(
    forecast: BudgetForecast,
    items: List[BudgetForecastItem],
    history: Optional[HistoricalProfileData] = None,
) -> Dict[str, Any]:
    """Строит сравнительную таблицу % прогноза и базы прошлых лет + пояснения."""
    exclude_payroll = bool(forecast.exclude_payroll)
    all_leaves = [it for it in items if not it.is_group]
    active_leaves = [it for it in all_leaves if not (exclude_payroll and it.item_type == "payroll")]
    annual_plan = _round2(sum(float(it.annual_plan or 0) for it in active_leaves))

    tot_c = [_round2(sum(float(it.contracting_months[m]) for it in active_leaves)) for m in range(12)]
    tot_p = [_round2(sum(float(it.payment_months[m]) for it in active_leaves)) for m in range(12)]
    tot_c_cum = _cum12(tot_c)
    tot_p_cum = _cum12(tot_p)

    sub_data_list: List[Dict[str, Any]] = []
    year_key_by_sid: Dict[int, str] = {}
    if history is not None and history.subsidies:
        year_key_by_sid = _sub_year_keys(history.subsidies)
        for sub in history.subsidies:
            sub_data_list.append(_extract_sub_base_data(history, sub))

    years_meta = [
        {
            "subsidy_id": sd["sid"],
            "name": sd["name"],
            "year": sd["year"],
            "weight": sd["weight"],
            "total_base": sd["total_base"],
            "goods_base": sd["goods_base"],
            "services_base": sd["services_base"],
            "base_source": sd["base_source"],
        }
        for sd in sub_data_list
    ]

    matched_plan_by_cat: Dict[int, float] = {}
    matched_cids: set[int] = set()
    for it in active_leaves:
        p_val = float(it.annual_plan or 0)
        for cid in (it.matched_category_ids or []):
            cid_i = int(cid)
            matched_cids.add(cid_i)
            matched_plan_by_cat[cid_i] = matched_plan_by_cat.get(cid_i, 0.0) + p_val

    all_driver_entries = [
        (
            it,
            [float(x) for x in (it.contracting_months or [0.0] * 12)],
            [float(x) for x in (it.payment_months or [0.0] * 12)],
        )
        for it in active_leaves
    ]

    def _period_row(key: str, label: str, q: int, month: Optional[int], is_q: bool, m_idx: int) -> Dict[str, Any]:
        fc = tot_c_cum[m_idx]
        fp = tot_p_cum[m_idx]
        fc_pct = _pct(fc, annual_plan)
        fp_pct = _pct(fp, annual_plan)
        by_yr_c: Dict[str, float] = {}
        by_yr_p: Dict[str, float] = {}
        pairs_c: List[Tuple[float, float, float]] = []
        pairs_p: List[Tuple[float, float, float]] = []
        for sd in sub_data_list:
            yk = year_key_by_sid[sd["sid"]]
            denom = sd["total_base"]
            cp = _pct(sd["total_c_cum"][m_idx], denom)
            pp = _pct(sd["total_p_cum"][m_idx], denom)
            by_yr_c[yk] = cp
            by_yr_p[yk] = pp
            pairs_c.append((sd["weight"], cp, denom))
            pairs_p.append((sd["weight"], pp, denom))
        avg_c = _weighted_avg_pct(pairs_c)
        avg_p = _weighted_avg_pct(pairs_p)
        expl = compose_period_explanation(
            forecast.target_year, sub_data_list, history, all_driver_entries, annual_plan,
            m_idx, None, avg_c, avg_p, fc_pct, fp_pct, matched_plan_by_cat, matched_cids,
        )
        return {
            "key": key,
            "label": label,
            "quarter": q,
            "month": month,
            "is_quarter": is_q,
            "forecast_contracting": fc,
            "forecast_contracting_pct": fc_pct,
            "base_avg_contracting_pct": avg_c,
            "base_by_year_contracting_pct": by_yr_c,
            "forecast_payment": fp,
            "forecast_payment_pct": fp_pct,
            "base_avg_payment_pct": avg_p,
            "base_by_year_payment_pct": by_yr_p,
            "explanation": expl,
        }

    periods_cumulative: List[Dict[str, Any]] = []
    for q in range(1, 5):
        m_start = (q - 1) * 3
        periods_cumulative.append(_period_row(f"Q{q}", f"Q{q} ({q} квартал)", q, None, True, m_start + 2))
        for m in range(m_start, m_start + 3):
            periods_cumulative.append(_period_row(f"M{m + 1}", MONTH_NAMES_RU[m], q, m + 1, False, m))

    def _split_12(arr12: List[float], target_g: float, g_sh: float) -> Tuple[List[float], List[float]]:
        g_arr = [_round2(arr12[m] * g_sh) for m in range(12)]
        if abs(target_g - sum(g_arr)) >= 0.01:
            nz = [m for m in range(12) if arr12[m] > 0]
            if nz:
                m_best = max(nz, key=lambda m: arr12[m])
                cand = _round2(g_arr[m_best] + _round2(target_g - sum(g_arr)))
                if 0.0 <= cand <= arr12[m_best] + 0.005:
                    g_arr[m_best] = min(_round2(arr12[m_best]), cand)
        s_arr = [_round2(arr12[m] - g_arr[m]) for m in range(12)]
        return g_arr, s_arr

    split_buckets: Dict[str, Dict[str, Any]] = {
        "goods": {"plan": 0.0, "c": [0.0] * 12, "p": [0.0] * 12, "drivers": [], "mixed": []},
        "services": {"plan": 0.0, "c": [0.0] * 12, "p": [0.0] * 12, "drivers": [], "mixed": []},
        "total": {"plan": annual_plan, "c": tot_c, "p": tot_p, "drivers": all_driver_entries, "mixed": []},
    }
    for it in active_leaves:
        plan_i = float(it.annual_plan or 0.0)
        c_i = [float(x) for x in (it.contracting_months or [0.0] * 12)]
        p_i = [float(x) for x in (it.payment_months or [0.0] * 12)]
        g_sh, s_sh = get_category_type_split(history, list(it.matched_category_ids or []), it.item_type)
        if g_sh + s_sh <= 0:
            continue
        g_plan = _round2(plan_i * g_sh)
        s_plan = _round2(plan_i - g_plan)
        g_c, s_c = _split_12(c_i, g_plan, g_sh)
        g_p, s_p = _split_12(p_i, g_plan, g_sh)
        is_mixed = g_sh > 0.01 and s_sh > 0.01
        if g_plan > 0 or sum(g_c) > 0 or sum(g_p) > 0:
            split_buckets["goods"]["plan"] = _round2(split_buckets["goods"]["plan"] + g_plan)
            for m in range(12):
                split_buckets["goods"]["c"][m] = _round2(split_buckets["goods"]["c"][m] + g_c[m])
                split_buckets["goods"]["p"][m] = _round2(split_buckets["goods"]["p"][m] + g_p[m])
            split_buckets["goods"]["drivers"].append((it, g_c, g_p))
            if is_mixed and it.item_type != "goods":
                split_buckets["goods"]["mixed"].append((g_plan, it))
        if s_plan > 0 or sum(s_c) > 0 or sum(s_p) > 0:
            split_buckets["services"]["plan"] = _round2(split_buckets["services"]["plan"] + s_plan)
            for m in range(12):
                split_buckets["services"]["c"][m] = _round2(split_buckets["services"]["c"][m] + s_c[m])
                split_buckets["services"]["p"][m] = _round2(split_buckets["services"]["p"][m] + s_p[m])
            split_buckets["services"]["drivers"].append((it, s_c, s_p))
            if is_mixed and it.item_type != "services":
                split_buckets["services"]["mixed"].append((s_plan, it))

    by_type_cumulative: List[Dict[str, Any]] = []
    for t_key in ("goods", "services", "total"):
        bucket = split_buckets[t_key]
        t_plan = bucket["plan"]
        tc_cum = _cum12(bucket["c"])
        tp_cum = _cum12(bucket["p"])
        c_field = f"{t_key}_c_cum" if t_key != "total" else "total_c_cum"
        p_field = f"{t_key}_p_cum" if t_key != "total" else "total_p_cum"
        b_field = f"{t_key}_base" if t_key != "total" else "total_base"
        t_filter = None if t_key == "total" else t_key

        mixed_note = ""
        if bucket["mixed"]:
            top_m = sorted(bucket["mixed"], key=lambda x: x[0], reverse=True)[:3]
            m_names = ", ".join(short_name(x[1].name, 26) for x in top_m)
            kind_ru = "товаров" if t_key == "goods" else "услуг"
            mixed_note = f" (в т.ч. доля {kind_ru} из {m_names})"

        for q in range(1, 5):
            m_idx = q * 3 - 1
            fc = tc_cum[m_idx]
            fp = tp_cum[m_idx]
            fc_pct = _pct(fc, t_plan)
            fp_pct = _pct(fp, t_plan)
            by_yr_c: Dict[str, float] = {}
            by_yr_p: Dict[str, float] = {}
            pairs_c: List[Tuple[float, float, float]] = []
            pairs_p: List[Tuple[float, float, float]] = []
            for sd in sub_data_list:
                yk = year_key_by_sid[sd["sid"]]
                denom = sd[b_field]
                cp = _pct(sd[c_field][m_idx], denom)
                pp = _pct(sd[p_field][m_idx], denom)
                by_yr_c[yk] = cp
                by_yr_p[yk] = pp
                pairs_c.append((sd["weight"], cp, denom))
                pairs_p.append((sd["weight"], pp, denom))
            avg_c = _weighted_avg_pct(pairs_c)
            avg_p = _weighted_avg_pct(pairs_p)
            expl = compose_period_explanation(
                forecast.target_year, sub_data_list, history, bucket["drivers"], t_plan,
                m_idx, t_filter, avg_c, avg_p, fc_pct, fp_pct, matched_plan_by_cat, matched_cids,
                mixed_note=mixed_note,
            )
            by_type_cumulative.append({
                "item_type": t_key,
                "item_type_label": _TYPE_LABELS[t_key],
                "quarter": q,
                "period_label": f"Q{q} ({q} квартал)",
                "annual_plan": t_plan,
                "forecast_contracting": fc,
                "forecast_contracting_pct": fc_pct,
                "base_avg_contracting_pct": avg_c,
                "base_by_year_contracting_pct": by_yr_c,
                "forecast_payment": fp,
                "forecast_payment_pct": fp_pct,
                "base_avg_payment_pct": avg_p,
                "base_by_year_payment_pct": by_yr_p,
                "explanation": expl,
            })

    by_item = _build_item_comparisons(active_leaves, all_leaves, exclude_payroll, history, sub_data_list)
    return {
        "annual_plan": annual_plan,
        "years": years_meta,
        "periods_cumulative": periods_cumulative,
        "by_type_cumulative": by_type_cumulative,
        "by_item": by_item,
    }
