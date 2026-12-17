"""Загрузка и подготовка иерархии ФЭО субсидии для выгрузки нарастающих показателей."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy
from app.services.feo_payroll import is_payroll_name
from app.services.forecast_history import load_historical_profiles
from app.services.item_type_split import kind_of
from app.services.semantic_embedder import classify_feo_item
from app.services.subsidy_budget import compute_budget_map

TYPE_ORDER = ("goods", "services", "payroll", "other")
TYPE_LABELS = {
    "goods": "Товары",
    "services": "Услуги",
    "payroll": "ФОТ",
    "other": "Прочее",
}


def round2(val: float) -> float:
    return round(float(val or 0.0), 2)


def _vec12(arr: Optional[List[float]]) -> List[float]:
    if not arr:
        return [0.0] * 12
    out = [float(x or 0.0) for x in arr[:12]]
    if len(out) < 12:
        out.extend([0.0] * (12 - len(out)))
    return out


def normalize_item_type(raw_type: Optional[str], name: str, note: str = "", is_payroll: bool = False) -> str:
    if is_payroll or is_payroll_name(name):
        return "payroll"
    val = str(raw_type or "").strip().lower()
    if val in TYPE_LABELS:
        return val
    if val == "товар":
        return "goods"
    if val in ("услуга", "работа"):
        return "services"
    inferred, _ = classify_feo_item(name, note)
    return inferred if inferred in TYPE_LABELS else "other"


def prepare_cumulative_tree(
    categories: List[Dict[str, Any]],
    contracting_by_cat: Dict[int, List[float]],
    payment_by_cat: Dict[int, List[float]],
    values_include_children: Optional[bool],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Строит нормализованное дерево категорий (учитывая прямые суммы на родителях)."""
    by_id: Dict[int, Dict[str, Any]] = {}
    children_ids: Dict[Optional[int], List[int]] = {}
    for c in categories:
        cid = int(c["id"])
        pid_raw = c.get("parent_id")
        pid = int(pid_raw) if pid_raw is not None else None
        plan_raw = c.get("annual_plan") if c.get("annual_plan") is not None else c.get("planned_budget", 0.0)
        by_id[cid] = {
            "id": cid,
            "parent_id": pid,
            "code": c.get("code") or "",
            "name": str(c.get("name") or f"Категория {cid}").strip(),
            "level": max(1, int(c.get("level") or 1)),
            "annual_plan": round2(float(plan_raw or 0.0)),
            "item_type": normalize_item_type(
                c.get("item_type"),
                str(c.get("name") or ""),
                str(c.get("description") or c.get("raw_note") or ""),
                bool(c.get("is_payroll")),
            ),
            "c_raw": _vec12(contracting_by_cat.get(cid)),
            "p_raw": _vec12(payment_by_cat.get(cid)),
        }
        children_ids.setdefault(pid, []).append(cid)

    root_ids = [cid for cid, n in by_id.items() if n["parent_id"] is None or n["parent_id"] not in by_id]
    if not root_ids:
        placeholder = {
            "uid": "empty_0",
            "code": "",
            "name": "Нет категорий ФЭО",
            "level": 1,
            "item_type": "other",
            "annual_plan": 0.0,
            "c_months": [0.0] * 12,
            "p_months": [0.0] * 12,
            "children": [],
            "group_type_label": TYPE_LABELS["other"],
        }
        return [placeholder], ["goods", "services"]

    def _build(cid: int, depth: int) -> Dict[str, Any]:
        node = by_id[cid]
        kids_raw = children_ids.get(cid, [])
        kids = [_build(k, depth + 1) for k in kids_raw]
        c_raw, p_raw = node["c_raw"], node["p_raw"]
        plan_raw = node["annual_plan"]

        if not kids:
            return {
                "uid": f"cat_{cid}",
                "code": node["code"],
                "name": node["name"],
                "level": depth,
                "item_type": node["item_type"],
                "annual_plan": plan_raw,
                "c_months": c_raw,
                "p_months": p_raw,
                "children": [],
                "group_type_label": TYPE_LABELS[node["item_type"]],
            }

        sum_ch_c = [sum(by_id[k]["c_raw"][m] for k in kids_raw) for m in range(12)]
        sum_ch_p = [sum(by_id[k]["p_raw"][m] for k in kids_raw) for m in range(12)]
        sum_ch_plan = sum(by_id[k]["annual_plan"] for k in kids_raw)

        if values_include_children is True:
            rolled_c, rolled_p = True, True
        elif values_include_children is False:
            rolled_c, rolled_p = False, False
        else:
            rolled_c = sum(sum_ch_c) > 0 and all(c_raw[m] + 0.05 >= sum_ch_c[m] for m in range(12))
            rolled_p = sum(sum_ch_p) > 0 and all(p_raw[m] + 0.05 >= sum_ch_p[m] for m in range(12))

        rem_c = [max(0.0, round2(c_raw[m] - sum_ch_c[m])) if rolled_c else round2(c_raw[m]) for m in range(12)]
        rem_p = [max(0.0, round2(p_raw[m] - sum_ch_p[m])) if rolled_p else round2(p_raw[m]) for m in range(12)]
        rolled_plan = values_include_children is True or (
            values_include_children is None and sum_ch_plan > 0 and plan_raw + 0.05 >= sum_ch_plan
        )
        rem_plan = max(0.0, round2(plan_raw - sum_ch_plan)) if rolled_plan else plan_raw

        if sum(rem_c) > 0.01 or sum(rem_p) > 0.01 or rem_plan > 0.01:
            kids.append({
                "uid": f"direct_{cid}",
                "code": node["code"],
                "name": f"Без детализации ({node['name']})",
                "level": depth + 1,
                "item_type": node["item_type"],
                "annual_plan": rem_plan,
                "c_months": rem_c,
                "p_months": rem_p,
                "children": [],
                "group_type_label": TYPE_LABELS[node["item_type"]],
            })

        leaf_types: set[str] = set()
        stack = list(kids)
        while stack:
            cur = stack.pop()
            if cur["children"]:
                stack.extend(cur["children"])
            else:
                leaf_types.add(cur["item_type"])
        grp_lbl = f"Раздел ({TYPE_LABELS[next(iter(leaf_types))]})" if len(leaf_types) == 1 else "Смешанный"

        return {
            "uid": f"cat_{cid}",
            "code": node["code"],
            "name": node["name"],
            "level": depth,
            "item_type": node["item_type"],
            "annual_plan": plan_raw,
            "c_months": c_raw,
            "p_months": p_raw,
            "children": kids,
            "group_type_label": grp_lbl,
        }

    roots = [_build(rid, 1) for rid in root_ids]
    type_totals = {t: 0.0 for t in TYPE_ORDER}
    stack = list(roots)
    while stack:
        cur = stack.pop()
        if cur["children"]:
            stack.extend(cur["children"])
        else:
            type_totals[cur["item_type"]] += cur["annual_plan"] + sum(cur["c_months"]) + sum(cur["p_months"])

    active_types = ["goods", "services"]
    for extra in ("payroll", "other"):
        if type_totals[extra] > 0.01:
            active_types.append(extra)
    return roots, active_types


def flatten_preorder(roots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []

    def _walk(node: Dict[str, Any]) -> None:
        out.append(node)
        for ch in node["children"]:
            _walk(ch)

    for r in roots:
        _walk(r)
    return out


async def load_subsidy_cumulative_inputs(
    db: AsyncSession,
    subsidy_id: int,
    org_id: Optional[int],
) -> Tuple[Subsidy, List[Dict[str, Any]], Dict[int, List[float]], Dict[int, List[float]]]:
    """Загружает субсидию, дерево FeoCategory, планы и реальные контрактации/оплаты из БД."""
    subsidy = await db.get(Subsidy, subsidy_id)
    if subsidy is None:
        raise HTTPException(404, "Субсидия не найдена")
    if org_id is not None and subsidy.org_id is not None and subsidy.org_id != org_id:
        raise HTTPException(403, "Нет доступа к субсидии другой организации")

    cats = (await db.execute(
        select(FeoCategory)
        .where(FeoCategory.subsidy_id == subsidy_id, FeoCategory.is_active.is_(True))
        .order_by(FeoCategory.level, FeoCategory.sort_order.nulls_last(), FeoCategory.id)
    )).scalars().all()
    cat_ids = [c.id for c in cats]

    planned_items = (await db.execute(
        select(FeoPlannedItem)
        .where(FeoPlannedItem.feo_category_id.in_(cat_ids), FeoPlannedItem.is_active.is_(True))
    )).scalars().all() if cat_ids else []
    budget_map = compute_budget_map(cats, planned_items)

    type_weights: Dict[int, Dict[str, float]] = {}
    for pi in planned_items:
        k = kind_of(pi.item_type)
        if k in ("goods", "services"):
            amt = float(pi.feo_amount or pi.amount or (float(pi.quantity or 0) * float(pi.unit_price or 0)) or 1.0)
            bucket = type_weights.setdefault(pi.feo_category_id, {})
            bucket[k] = bucket.get(k, 0.0) + max(amt, 1.0)

    p_rows = (await db.execute(
        select(Purchase.id, Purchase.feo_category_id, Purchase.item_type, Purchase.planned_total_price)
        .where(Purchase.subsidy_id == subsidy_id, Purchase.stopped_at.is_(None))
    )).all()
    p_cat_map = {r.id: r.feo_category_id for r in p_rows}
    for r in p_rows:
        if r.feo_category_id:
            k = kind_of(r.item_type)
            if k in ("goods", "services"):
                bucket = type_weights.setdefault(r.feo_category_id, {})
                bucket[k] = bucket.get(k, 0.0) + max(float(r.planned_total_price or 0), 1.0)

    if p_rows:
        pi_rows = (await db.execute(
            select(PurchaseItem.purchase_id, PurchaseItem.feo_category_id, PurchaseItem.item_type, PurchaseItem.final_total, PurchaseItem.total_price)
            .where(PurchaseItem.purchase_id.in_(list(p_cat_map.keys())))
        )).all()
        for pir in pi_rows:
            cid = pir.feo_category_id or p_cat_map.get(pir.purchase_id)
            if cid:
                k = kind_of(pir.item_type)
                if k in ("goods", "services"):
                    amt = float(pir.final_total or pir.total_price or 0)
                    bucket = type_weights.setdefault(cid, {})
                    bucket[k] = bucket.get(k, 0.0) + max(amt, 1.0)

    by_id = {c.id: c for c in cats}
    children_ids_map: Dict[Optional[int], List[int]] = {}
    for c in cats:
        children_ids_map.setdefault(c.parent_id, []).append(c.id)

    def _is_payroll_tree(cat: FeoCategory) -> bool:
        cur: Optional[FeoCategory] = cat
        seen: set[int] = set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            if cur.is_payroll or is_payroll_name(cur.name):
                return True
            cur = by_id.get(cur.parent_id) if cur.parent_id else None
        return False

    cat_dicts: List[Dict[str, Any]] = []
    for c in cats:
        is_pr = _is_payroll_tree(c)
        if is_pr:
            it_type = "payroll"
        elif type_weights.get(c.id):
            it_type = max(type_weights[c.id].items(), key=lambda kv: kv[1])[0]
        else:
            it_type, _ = classify_feo_item(c.name, c.description or "")

        kids_of_c = children_ids_map.get(c.id, [])
        if kids_of_c:
            ch_plan_sum = sum(float(budget_map.get(kid_id, 0.0)) for kid_id in kids_of_c)
            plan_val = max(0.0, round2(float(budget_map.get(c.id, 0.0)) - ch_plan_sum))
        else:
            plan_val = float(budget_map.get(c.id, 0.0))
            if plan_val == 0.0:
                if c.plan_source == "manual_sum" and c.manual_plan_amount is not None:
                    plan_val = float(c.manual_plan_amount)
                elif c.planned_quantity is not None and c.planned_amount is not None:
                    plan_val = float(c.planned_quantity) * float(c.planned_amount)

        cat_dicts.append({
            "id": c.id,
            "parent_id": c.parent_id,
            "code": c.code,
            "name": c.name,
            "level": c.level,
            "annual_plan": plan_val,
            "item_type": it_type,
            "is_payroll": is_pr,
            "description": c.description or "",
        })

    history = await load_historical_profiles(db, [subsidy_id], rollup_parents=False)
    return (
        subsidy,
        cat_dicts,
        history.contracting_by_sub_cat.get(subsidy_id, {}),
        history.payment_by_sub_cat.get(subsidy_id, {}),
    )
