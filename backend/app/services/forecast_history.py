"""Загрузка исторических помесячных профилей контрактации и оплат из БД."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_statement import BankPayment
from app.models.contract import Contract
from app.models.feo_category import FeoCategory
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy


@dataclass
class HistoricalProfileData:
    subsidies: List[Dict] = field(default_factory=list)  # [{id, name, year, weight}]
    candidates: List[Dict] = field(default_factory=list)  # [{id, subsidy_id, year, name, description, code, is_payroll}]
    # {subsidy_id: {cat_id: [12 floats]}}
    contracting_by_sub_cat: Dict[int, Dict[int, List[float]]] = field(default_factory=dict)
    payment_by_sub_cat: Dict[int, Dict[int, List[float]]] = field(default_factory=dict)
    # Последний активный месяц (0..11) в субсидии (защита от нулевых хвостов неполного года)
    last_active_contract_month: Dict[int, int] = field(default_factory=dict)
    last_active_payment_month: Dict[int, int] = field(default_factory=dict)
    category_meta: Dict[int, Dict] = field(default_factory=dict)


def _empty12() -> List[float]:
    return [0.0] * 12


def _add_month(store: Dict[int, Dict[int, List[float]]], sub_id: int, cat_id: int, month_1b: int, amount: float) -> None:
    if amount <= 0 or not (1 <= month_1b <= 12):
        return
    sub_map = store.setdefault(sub_id, {})
    arr = sub_map.setdefault(cat_id, _empty12())
    arr[month_1b - 1] += float(amount)


def _last_active_idx(sub_map: Dict[int, List[float]]) -> int:
    last_idx = -1
    for arr in sub_map.values():
        for m in range(11, -1, -1):
            if arr[m] > 0 and m > last_idx:
                last_idx = m
                break
    return last_idx


async def load_historical_profiles(
    db: AsyncSession,
    source_subsidy_ids: List[int],
    year_weights: Optional[Dict[str, float]] = None,
    rollup_parents: bool = True,
) -> HistoricalProfileData:
    """Агрегирует контрактацию (Purchase/Contract) и оплаты (Payment/BankPayment)
    по месяцам 1..12 в разрезе feo_category_id для выбранных субсидий."""
    data = HistoricalProfileData()
    sub_ids = [int(s) for s in (source_subsidy_ids or []) if s]
    if not sub_ids:
        return data

    weights_in = {str(k): float(v) for k, v in (year_weights or {}).items()}
    subs = (await db.execute(select(Subsidy).where(Subsidy.id.in_(sub_ids)))).scalars().all()
    sub_year_map: Dict[int, int] = {}
    for s in subs:
        w = weights_in.get(str(s.year), weights_in.get(str(s.id), 1.0))
        if w <= 0:
            w = 1.0
        sub_year_map[s.id] = int(s.year)
        data.subsidies.append({"id": s.id, "name": s.name, "year": int(s.year), "weight": float(w)})

    cats = (await db.execute(
        select(FeoCategory).where(FeoCategory.subsidy_id.in_(sub_ids))
    )).scalars().all()
    cat_children: Dict[int, List[int]] = {}
    cat_by_id: Dict[int, FeoCategory] = {}
    for c in cats:
        cat_by_id[c.id] = c
        if c.parent_id:
            cat_children.setdefault(c.parent_id, []).append(c.id)

    for c in cats:
        full_name = c.name
        if c.parent_id and c.parent_id in cat_by_id:
            full_name = f"{cat_by_id[c.parent_id].name} / {c.name}"
        meta = {
            "id": c.id,
            "subsidy_id": c.subsidy_id,
            "year": sub_year_map.get(c.subsidy_id, 0),
            "name": c.name,
            "full_name": full_name,
            "description": c.description or "",
            "code": c.code or "",
            "is_payroll": bool(c.is_payroll),
        }
        data.category_meta[c.id] = meta
        data.candidates.append(meta)

    # 1. Закупки и их позиции для контрактации + пропорции категорий
    purchases = (await db.execute(
        select(Purchase, Contract.date.label("c_date"), Contract.start_date.label("c_start"))
        .outerjoin(Contract, Purchase.contract_id == Contract.id)
        .where(Purchase.subsidy_id.in_(sub_ids), Purchase.stopped_at.is_(None))
    )).all()

    purchase_ids = [row[0].id for row in purchases]
    items_by_purchase: Dict[int, List[PurchaseItem]] = {}
    if purchase_ids:
        pi_rows = (await db.execute(
            select(PurchaseItem).where(PurchaseItem.purchase_id.in_(purchase_ids))
        )).scalars().all()
        for pi in pi_rows:
            items_by_purchase.setdefault(pi.purchase_id, []).append(pi)

    purchase_cat_shares: Dict[int, Tuple[int, List[Tuple[int, float]]]] = {}
    for p, c_date, c_start in purchases:
        if p.status in ("cancelled", "rejected", "stopped"):
            continue
        p_items = items_by_purchase.get(p.id, [])
        cat_weights: Dict[int, float] = {}
        for pi in p_items:
            cid = pi.feo_category_id or p.feo_category_id
            if cid:
                val = float(pi.final_total or pi.total_price or pi.planned_total or 0)
                cat_weights[cid] = cat_weights.get(cid, 0.0) + max(val, 0.0)
        if not cat_weights and p.feo_category_id:
            cat_weights[p.feo_category_id] = 1.0
        tot_w = sum(cat_weights.values())
        if tot_w > 0:
            shares = [(cid, w / tot_w) for cid, w in cat_weights.items()]
        elif cat_weights:
            eq = 1.0 / len(cat_weights)
            shares = [(cid, eq) for cid in cat_weights]
        else:
            shares = []
        if shares:
            purchase_cat_shares[p.id] = (p.subsidy_id, shares)

        # Контрактация
        c_amt = float(p.contract_price or p.final_total_amount or p.total_nmck or p.planned_total_price or 0)
        dt = (
            p.contract_date
            or p.order_date
            or c_date
            or p.procurement_order_date
            or p.procurement_planned_date
            or c_start
            or p.service_start_date
        )
        if dt is not None and c_amt > 0 and shares:
            for cid, sh in shares:
                _add_month(data.contracting_by_sub_cat, p.subsidy_id, cid, dt.month, c_amt * sh)

    # 2. Оплаты: Payment (+ связанный BankPayment) -> прямой BankPayment -> Purchase.payment_amount fallback
    seen_bp_ids: set[int] = set()
    purchases_with_payments: set[int] = set()
    if purchase_ids:
        pay_rows = (await db.execute(
            select(Payment, BankPayment.payment_date.label("bp_date"))
            .outerjoin(BankPayment, Payment.bank_payment_id == BankPayment.id)
            .where(Payment.purchase_id.in_(purchase_ids))
        )).all()
        for pay, bp_date in pay_rows:
            if pay.bank_payment_id:
                seen_bp_ids.add(pay.bank_payment_id)
            dt = bp_date or pay.payment_date or pay.service_period
            amt = float(pay.amount or 0)
            if dt is not None and amt > 0 and pay.purchase_id in purchase_cat_shares:
                purchases_with_payments.add(pay.purchase_id)
                sub_id, shares = purchase_cat_shares[pay.purchase_id]
                for cid, sh in shares:
                    _add_month(data.payment_by_sub_cat, sub_id, cid, dt.month, amt * sh)

        bp_rows = (await db.execute(
            select(BankPayment).where(BankPayment.matched_purchase_id.in_(purchase_ids))
        )).scalars().all()
        for bp in bp_rows:
            if bp.id in seen_bp_ids:
                continue
            dt = bp.payment_date
            amt = float(bp.amount or 0)
            if dt is not None and amt > 0 and bp.matched_purchase_id in purchase_cat_shares:
                purchases_with_payments.add(bp.matched_purchase_id)
                sub_id, shares = purchase_cat_shares[bp.matched_purchase_id]
                for cid, sh in shares:
                    _add_month(data.payment_by_sub_cat, sub_id, cid, dt.month, amt * sh)

    for p, _, _ in purchases:
        if p.id in purchases_with_payments or p.id not in purchase_cat_shares:
            continue
        amt = float(p.payment_amount or p.payment_amount_declared or 0)
        dt = p.payment_doc_date or p.planned_payment_month
        if dt is not None and amt > 0:
            sub_id, shares = purchase_cat_shares[p.id]
            for cid, sh in shares:
                _add_month(data.payment_by_sub_cat, sub_id, cid, dt.month, amt * sh)

    # Агрегация на родительские категории (если закупки были на дочерних)
    def _rollup_parents(store: Dict[int, Dict[int, List[float]]]) -> None:
        for sub_id, cat_map in store.items():
            for parent_id, ch_ids in cat_children.items():
                if parent_id not in cat_map:
                    agg = _empty12()
                    for ch_id in ch_ids:
                        if ch_id in cat_map:
                            for m in range(12):
                                agg[m] += cat_map[ch_id][m]
                    if sum(agg) > 0:
                        cat_map[parent_id] = agg

    if rollup_parents:
        _rollup_parents(data.contracting_by_sub_cat)
        _rollup_parents(data.payment_by_sub_cat)

    for s in data.subsidies:
        sid = s["id"]
        data.last_active_contract_month[sid] = _last_active_idx(data.contracting_by_sub_cat.get(sid, {}))
        data.last_active_payment_month[sid] = _last_active_idx(data.payment_by_sub_cat.get(sid, {}))

    return data


def blend_category_profile(
    data: HistoricalProfileData,
    category_ids: List[int],
    kind: str,  # "contracting" | "payment"
) -> List[float]:
    """Смешивает 12-месячный профиль категории по нескольким годам/субсидиям с весами
    и защитой от нулевых хвостов незавершённого года. Возвращает нормализованные доли (сумма=1)
    или 12 нулей, если истории нет."""
    if not category_ids or not data.subsidies:
        return _empty12()

    store = data.contracting_by_sub_cat if kind == "contracting" else data.payment_by_sub_cat
    last_active_map = data.last_active_contract_month if kind == "contracting" else data.last_active_payment_month

    # Сопоставляем выбранные category_ids с каждой субсидией (по прямому ID или по имени категории)
    selected_names = {
        data.category_meta[cid]["name"].lower().strip()
        for cid in category_ids
        if cid in data.category_meta
    }

    per_sub_shares: List[Tuple[int, float, List[float], int]] = []
    for sub in data.subsidies:
        sid = sub["id"]
        w = float(sub["weight"])
        cat_map = store.get(sid, {})
        raw = _empty12()
        for cid in category_ids:
            if cid in cat_map:
                for m in range(12):
                    raw[m] += cat_map[cid][m]
        if sum(raw) <= 0 and selected_names:
            for cand_cid, arr in cat_map.items():
                meta = data.category_meta.get(cand_cid)
                if meta and meta["name"].lower().strip() in selected_names:
                    for m in range(12):
                        raw[m] += arr[m]
        tot = sum(raw)
        if tot > 0:
            shares = [v / tot for v in raw]
            last_m = last_active_map.get(sid, 11)
            per_sub_shares.append((sid, w, shares, last_m))

    if not per_sub_shares:
        return _empty12()

    multi_sub = len(data.subsidies) > 1
    blended = _empty12()
    for m in range(12):
        num = 0.0
        den = 0.0
        for _, w, shares, last_m in per_sub_shares:
            if multi_sub and last_m >= 0 and m > last_m:
                continue
            num += w * shares[m]
            den += w
        if den > 0:
            blended[m] = num / den
        elif not multi_sub:
            blended[m] = per_sub_shares[0][2][m]

    tot_b = sum(blended)
    if tot_b <= 0:
        return _empty12()
    return [v / tot_b for v in blended]
