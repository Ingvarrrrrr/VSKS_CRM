"""Движок расчёта прогноза расходов (матчинг, режимы, итоги, предупреждения, дерево периодов)."""
from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_forecast import BudgetForecast, BudgetForecastItem, FeoForecastMapping
from app.services import semantic_embedder
from app.services.forecast_base_comparison import build_base_comparison
from app.services.forecast_history import (
    HistoricalProfileData,
    blend_category_profile,
    load_historical_profiles,
)
from app.utils.text import normalize_feo_name

MONTH_NAMES_RU = (
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
_ALL_ITEM_TYPES = ("goods", "services", "payroll", "other")


def round2(v: float) -> float:
    return round(float(v), 2)


def distribute_amount(annual_plan: float, shares: List[float]) -> List[float]:
    """Распределяет годовую сумму по 12 долям с точностью до копейки (сумма == annual_plan)."""
    total = round2(annual_plan)
    if total <= 0:
        return [0.0] * 12
    s_sum = sum(max(0.0, float(x)) for x in shares)
    if s_sum <= 0:
        shares = [1.0 / 12.0] * 12
        s_sum = 1.0
    norm = [max(0.0, float(x)) / s_sum for x in shares]
    out = [round2(total * p) for p in norm]
    diff = round2(total - sum(out))
    if abs(diff) >= 0.01:
        max_idx = max(range(12), key=lambda i: norm[i])
        out[max_idx] = round2(out[max_idx] + diff)
    return out


def compute_uniform_months(annual_plan: float) -> List[float]:
    return distribute_amount(annual_plan, [1.0] * 12)


def compute_event_months(
    annual_plan: float,
    event_quarter: Optional[int] = None,
    event_month: Optional[int] = None,
    advance_percent: Optional[float] = None,
    payment_lag_months: int = 1,
) -> Tuple[List[float], List[float]]:
    """Рассчитывает профили контрактации и оплаты для режима «Мероприятие»."""
    total = round2(annual_plan)
    c_months = [0.0] * 12
    p_months = [0.0] * 12
    if total <= 0:
        return c_months, p_months

    if event_month is not None and 1 <= event_month <= 12:
        m_idx = event_month - 1
    elif event_quarter is not None and 1 <= event_quarter <= 4:
        m_idx = (event_quarter - 1) * 3
    else:
        m_idx = 3  # Апрель (Q2) по умолчанию

    c_months[m_idx] = total
    adv = 30.0 if advance_percent is None else max(0.0, min(100.0, float(advance_percent)))
    adv_amt = round2(total * adv / 100.0)
    close_amt = round2(total - adv_amt)
    close_idx = min(11, m_idx + max(0, payment_lag_months))
    p_months[m_idx] = round2(p_months[m_idx] + adv_amt)
    p_months[close_idx] = round2(p_months[close_idx] + close_amt)
    return c_months, p_months


def quarters_from_months(months: List[float]) -> List[float]:
    m = [float(x) for x in (months or [0.0] * 12)] + [0.0] * 12
    return [
        round2(sum(m[0:3])),
        round2(sum(m[3:6])),
        round2(sum(m[6:9])),
        round2(sum(m[9:12])),
    ]


def has_balance_warning(annual_plan: float, c_months: List[float], p_months: List[float]) -> bool:
    plan = round2(annual_plan)
    return abs(sum(c_months) - plan) > 0.05 or abs(sum(p_months) - plan) > 0.05


def has_timing_warning(c_months: List[float], p_months: List[float]) -> bool:
    cum_c = 0.0
    cum_p = 0.0
    for m in range(12):
        cum_c += float(c_months[m])
        cum_p += float(p_months[m])
        if cum_p > cum_c + 0.05:
            return True
    return False


def _shift_contracting_forward(c: List[float], p: List[float], tol: float, do_round: bool) -> None:
    for i in range(12):
        need = sum(p[:i + 1]) - sum(c[:i + 1])
        if do_round:
            need = round2(need)
        if need <= tol:
            continue
        for j in range(i + 1, 12):
            if need <= tol:
                break
            if c[j] <= 0:
                continue
            take = min(c[j], need)
            c[j] = round2(c[j] - take) if do_round else (c[j] - take)
            c[i] = round2(c[i] + take) if do_round else (c[i] + take)
            need = round2(need - take) if do_round else (need - take)


def _enforce_contracting_leads_payment(contracting: List[float], payment: List[float]) -> List[float]:
    """Гарантирует cum_contracting >= cum_payment в каждом месяце с сохранением годовой суммы."""
    c = [max(0.0, float(x)) for x in (list(contracting) + [0.0] * 12)[:12]]
    p = [max(0.0, float(x)) for x in (list(payment) + [0.0] * 12)[:12]]
    _shift_contracting_forward(c, p, 1e-6, do_round=False)

    c = [round2(x) for x in c]
    p_r = [round2(x) for x in p]
    _shift_contracting_forward(c, p_r, 0.005, do_round=True)

    diff = round2(sum(p_r) - sum(c))
    if abs(diff) >= 0.01:
        for k in range(11, -1, -1):
            if c[k] <= 0:
                continue
            if diff > 0:
                c[k] = round2(c[k] + diff)
                break
            max_cut = min([c[k], -diff] + [max(0.0, round2(sum(c[:m + 1]) - sum(p_r[:m + 1]))) for m in range(k, 12)])
            if max_cut >= 0.01:
                c[k] = round2(c[k] - max_cut)
                diff = round2(diff + max_cut)
            if abs(diff) < 0.01:
                break
    return c


async def load_org_mappings(db: AsyncSession, org_id: Optional[int]) -> Dict[str, FeoForecastMapping]:
    q = select(FeoForecastMapping)
    if org_id is not None:
        q = q.where(FeoForecastMapping.org_id == org_id)
    else:
        q = q.where(FeoForecastMapping.org_id.is_(None))
    rows = (await db.execute(q)).scalars().all()
    return {r.normalized_name: r for r in rows}


def _match_and_calculate_leaf(
    item: BudgetForecastItem,
    history: HistoricalProfileData,
    org_mappings: Dict[str, FeoForecastMapping],
    exclude_payroll: bool,
    rematch: bool = False,
) -> None:
    plan = float(item.annual_plan or 0)
    if exclude_payroll and item.item_type == "payroll":
        item.contracting_months = [0.0] * 12
        item.payment_months = [0.0] * 12
        item.match_reason = "Исключено из расчёта (ФОТ)"
        return

    # 1. Матчинг категории (если mode=='history' или нужно обновить привязку)
    norm_name = normalize_feo_name(item.name)
    saved_map = org_mappings.get(norm_name)
    had_match = bool(item.matched_category_ids)

    if not rematch and item.matched_category_ids:
        pass  # оставляем ручную/сохранённую привязку на строке
    elif saved_map and saved_map.matched_category_ids:
        item.matched_category_ids = list(saved_map.matched_category_ids)
        item.matched_category_names = list(saved_map.matched_category_names or [])
        item.match_confidence = 1.0
        item.match_reason = "Сохранённая привязка пользователя"
        if saved_map.item_type:
            item.item_type = saved_map.item_type
    elif history.candidates:
        matches = semantic_embedder.match_best(item.name, history.candidates, top_k=3)
        if matches and matches[0]["score"] >= 0.42:
            best = matches[0]
            item.matched_category_ids = [int(best["id"])]
            item.matched_category_names = [best["name"]]
            item.match_confidence = float(best["score"])
            item.match_reason = str(best.get("reason") or "")
        else:
            item.matched_category_ids = []
            item.matched_category_names = []
            item.match_confidence = float(matches[0]["score"]) if matches else 0.0
            item.match_reason = "Профиль по истории не найден — равномерно по 1/12"
    else:
        item.matched_category_ids = []
        item.matched_category_names = []
        item.match_confidence = 0.0
        item.match_reason = "Нет базовых субсидий — равномерно по 1/12"

    # Статьи с найденной историей по умолчанию считаем по фактическому профилю ('history')
    if (rematch or not had_match) and item.matched_category_ids and item.mode != "manual":
        item.mode = "history"

    # 2. Расчёт 12-месячных профилей по режиму
    if item.mode == "uniform":
        item.contracting_months = compute_uniform_months(plan)
        item.payment_months = compute_uniform_months(plan)
        if not item.match_reason:
            item.match_reason = "Равномерно по 1/12 в год"
    elif item.mode == "event":
        existing_c = [float(x) for x in (item.contracting_months or [])]
        existing_p = [float(x) for x in (item.payment_months or [])]
        if len(existing_c) == 12 and sum(existing_c) > 0:
            item.contracting_months = distribute_amount(plan, existing_c)
            item.payment_months = distribute_amount(plan, existing_p if sum(existing_p) > 0 else existing_c)
        else:
            c_m, p_m = compute_event_months(plan)
            item.contracting_months = c_m
            item.payment_months = p_m
        if not item.match_reason:
            item.match_reason = "Мероприятие (контрактация к дате, аванс + закрытие)"
    elif item.mode == "manual":
        c_m = [round2(float(x)) for x in (item.contracting_months or [0.0] * 12)]
        p_m = [round2(float(x)) for x in (item.payment_months or [0.0] * 12)]
        if len(c_m) != 12:
            c_m = compute_uniform_months(plan)
        if len(p_m) != 12:
            p_m = compute_uniform_months(plan)
        item.contracting_months = c_m
        item.payment_months = p_m
    else:  # "history"
        c_prof = blend_category_profile(history, list(item.matched_category_ids or []), "contracting")
        p_prof = blend_category_profile(history, list(item.matched_category_ids or []), "payment")
        has_c = sum(c_prof) > 0
        has_p = sum(p_prof) > 0
        if has_c and has_p:
            item.contracting_months = distribute_amount(plan, c_prof)
            item.payment_months = distribute_amount(plan, p_prof)
        elif has_c:
            item.contracting_months = distribute_amount(plan, c_prof)
            item.payment_months = distribute_amount(plan, c_prof)
            item.match_reason = f"{item.match_reason}; оплаты по профилю контрактации"
        elif has_p:
            item.contracting_months = distribute_amount(plan, p_prof)
            item.payment_months = distribute_amount(plan, p_prof)
            item.match_reason = f"{item.match_reason}; контрактация по профилю оплат"
        else:
            item.contracting_months = compute_uniform_months(plan)
            item.payment_months = compute_uniform_months(plan)
            if not item.matched_category_ids:
                item.match_reason = "Профиль по истории не найден — равномерно по 1/12"
            else:
                item.match_reason = f"{item.match_reason} (нет транзакций в истории — 1/12)"

    if item.mode != "manual":
        item.contracting_months = _enforce_contracting_leads_payment(
            item.contracting_months,
            item.payment_months,
        )


def rollup_forecast_groups(items: List[BudgetForecastItem], exclude_payroll: bool = False) -> None:
    """Агрегирует годовой план и 12-месячные массивы снизу вверх по группам."""
    children_map: Dict[Optional[int], List[BudgetForecastItem]] = {}
    for it in items:
        children_map.setdefault(it.parent_id, []).append(it)

    for it in reversed(items):
        ch = children_map.get(it.id)
        if ch:
            it.is_group = True
            active_ch = [
                c for c in ch
                if not (exclude_payroll and not c.is_group and c.item_type == "payroll")
            ]
            it.annual_plan = Decimal(str(round2(sum(float(c.annual_plan or 0) for c in active_ch))))
            it.contracting_months = [
                round2(sum(float(c.contracting_months[m]) for c in ch))
                for m in range(12)
            ]
            it.payment_months = [
                round2(sum(float(c.payment_months[m]) for c in ch))
                for m in range(12)
            ]


async def recalculate_forecast_items(
    db: AsyncSession,
    forecast: BudgetForecast,
    items: List[BudgetForecastItem],
    rematch_all: bool = False,
) -> HistoricalProfileData:
    history = await load_historical_profiles(
        db,
        list(forecast.source_subsidy_ids or []),
        dict(forecast.year_weights or {}),
    )
    org_mappings = await load_org_mappings(db, forecast.org_id)
    for it in items:
        if not it.is_group:
            _match_and_calculate_leaf(
                it,
                history,
                org_mappings,
                exclude_payroll=bool(forecast.exclude_payroll),
                rematch=rematch_all,
            )
    rollup_forecast_groups(items, exclude_payroll=bool(forecast.exclude_payroll))
    return history


def build_forecast_response(
    forecast: BudgetForecast,
    items: List[BudgetForecastItem],
    source_subsidies: Optional[List[Dict[str, Any]]] = None,
    history: Optional[HistoricalProfileData] = None,
) -> Dict[str, Any]:
    """Собирает полный ответ ForecastDetailOut (items, summary, by_period, warnings, base_comparison)."""
    exclude_payroll = bool(forecast.exclude_payroll)
    out_items: List[Dict[str, Any]] = []

    leaves = [it for it in items if not it.is_group]
    active_leaves = [
        it for it in leaves
        if not (exclude_payroll and it.item_type == "payroll")
    ]

    items_by_id = {it.id: it for it in items}
    for it in items:
        c_m = [round2(float(x)) for x in (it.contracting_months or [0.0] * 12)]
        p_m = [round2(float(x)) for x in (it.payment_months or [0.0] * 12)]
        plan = float(it.annual_plan or 0)
        excluded = exclude_payroll and not it.is_group and it.item_type == "payroll"
        b_warn_flag = False if excluded else has_balance_warning(plan, c_m, p_m)
        t_warn_flag = False if excluded else has_timing_warning(c_m, p_m)
        b_warn = "Сумма по месяцам отличается от годового плана" if b_warn_flag else None
        t_warn = "Накопительная оплата превышает контрактацию" if t_warn_flag else None
        out_items.append({
            "id": it.id,
            "forecast_id": it.forecast_id,
            "parent_id": it.parent_id,
            "sort_order": it.sort_order,
            "code": it.code,
            "name": it.name,
            "level": it.level,
            "is_group": bool(it.is_group),
            "item_type": it.item_type,
            "annual_plan": round2(plan),
            "mode": it.mode,
            "matched_category_ids": list(it.matched_category_ids or []),
            "matched_category_names": list(it.matched_category_names or []),
            "match_confidence": it.match_confidence,
            "match_reason": it.match_reason,
            "contracting_months": c_m,
            "payment_months": p_m,
            "contracting_quarters": quarters_from_months(c_m),
            "payment_quarters": quarters_from_months(p_m),
            "contracting_total": round2(sum(c_m)),
            "payment_total": round2(sum(p_m)),
            "balance_warning": b_warn,
            "timing_warning": t_warn,
            "raw_note": it.raw_note,
        })

    tot_plan = round2(sum(float(it.annual_plan or 0) for it in active_leaves))
    tot_c = [round2(sum(float(it.contracting_months[m]) for it in active_leaves)) for m in range(12)]
    tot_p = [round2(sum(float(it.payment_months[m]) for it in active_leaves)) for m in range(12)]

    by_type: Dict[str, Dict[str, Any]] = {}
    for t_key in _ALL_ITEM_TYPES:
        t_leaves = [it for it in active_leaves if it.item_type == t_key]
        tc = [round2(sum(float(it.contracting_months[m]) for it in t_leaves)) for m in range(12)]
        tp = [round2(sum(float(it.payment_months[m]) for it in t_leaves)) for m in range(12)]
        by_type[t_key] = {
            "annual_plan": round2(sum(float(it.annual_plan or 0) for it in t_leaves)),
            "contracting_months": tc,
            "payment_months": tp,
            "contracting_quarters": quarters_from_months(tc),
            "payment_quarters": quarters_from_months(tp),
            "contracting_total": round2(sum(tc)),
            "payment_total": round2(sum(tp)),
        }

    sum_b_warn = has_balance_warning(tot_plan, tot_c, tot_p) or any(
        bool(o["balance_warning"]) for o in out_items if not o["is_group"]
    )
    sum_t_warn = has_timing_warning(tot_c, tot_p)
    warnings: List[str] = []
    if sum_b_warn:
        warnings.append("Распределение по месяцам отличается от годового плана")
    if sum_t_warn:
        warnings.append("Накопительная оплата превышает накопительную контрактацию")

    # Дерево периодов: Q1..Q4 -> Месяц 1..12 -> Статьи
    by_period: List[Dict[str, Any]] = []
    cum_c = 0.0
    cum_p = 0.0
    for q in range(1, 5):
        m_start = (q - 1) * 3
        q_months_nodes: List[Dict[str, Any]] = []
        q_c = 0.0
        q_p = 0.0
        for m in range(m_start, m_start + 3):
            m_c = tot_c[m]
            m_p = tot_p[m]
            q_c += m_c
            q_p += m_p
            cum_c += m_c
            cum_p += m_p
            m_items: List[Dict[str, Any]] = []
            for it in active_leaves:
                ic = round2(float(it.contracting_months[m]))
                ip = round2(float(it.payment_months[m]))
                if ic > 0 or ip > 0:
                    it_cum_c = sum(float(it.contracting_months[k]) for k in range(m + 1))
                    it_cum_p = sum(float(it.payment_months[k]) for k in range(m + 1))
                    parent_obj = items_by_id.get(it.parent_id) if it.parent_id else None
                    m_items.append({
                        "item_id": it.id,
                        "code": it.code,
                        "name": it.name,
                        "parent_name": parent_obj.name if parent_obj else None,
                        "item_type": it.item_type,
                        "mode": it.mode,
                        "contracting": ic,
                        "payment": ip,
                        "cumulative_gap": round2(it_cum_c - it_cum_p),
                        "match_reason": it.match_reason,
                    })
            q_months_nodes.append({
                "month": m + 1,
                "month_name": MONTH_NAMES_RU[m],
                "label": MONTH_NAMES_RU[m],
                "contracting": round2(m_c),
                "payment": round2(m_p),
                "cumulative_gap": round2(cum_c - cum_p),
                "items": m_items,
            })
        by_period.append({
            "quarter": q,
            "label": f"Q{q} ({MONTH_NAMES_RU[m_start]}–{MONTH_NAMES_RU[m_start + 2]})",
            "contracting": round2(q_c),
            "payment": round2(q_p),
            "cumulative_gap": round2(cum_c - cum_p),
            "months": q_months_nodes,
        })

    return {
        "id": forecast.id,
        "org_id": forecast.org_id,
        "created_by_id": forecast.created_by_id,
        "name": forecast.name,
        "target_year": forecast.target_year,
        "source_type": forecast.source_type,
        "target_subsidy_id": forecast.target_subsidy_id,
        "source_subsidy_ids": list(forecast.source_subsidy_ids or []),
        "year_weights": dict(forecast.year_weights or {}),
        "exclude_payroll": exclude_payroll,
        "total_annual_plan": tot_plan,
        "total_contracting": round2(sum(tot_c)),
        "total_payment": round2(sum(tot_p)),
        "items_count": len(out_items),
        "warnings": warnings,
        "created_at": forecast.created_at,
        "updated_at": forecast.updated_at,
        "items": out_items,
        "summary": {
            "total_annual_plan": tot_plan,
            "contracting_months": tot_c,
            "payment_months": tot_p,
            "contracting_quarters": quarters_from_months(tot_c),
            "payment_quarters": quarters_from_months(tot_p),
            "contracting_total": round2(sum(tot_c)),
            "payment_total": round2(sum(tot_p)),
            "by_type": by_type,
            "balance_warning": sum_b_warn,
            "timing_warning": sum_t_warn,
            "warnings": warnings,
        },
        "by_period": by_period,
        "source_subsidies": source_subsidies or [],
        "base_comparison": build_base_comparison(forecast, items, history),
    }
