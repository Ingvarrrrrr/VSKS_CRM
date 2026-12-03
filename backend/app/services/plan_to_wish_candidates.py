"""Подбор кандидатов каталога для «Из плана — в заявку» (plan-to-wish).

Вынесено из app/services/plan_to_wish.py (Правило №5 — < 500 строк на файл)
без изменения логики; ре-экспортируется оттуда как build_plan_to_wish_candidates.
"""
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.product import Product
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.user import User
from app.services.dictionaries import STATUS_LABELS
from app.services.feo_plan_fact import planned_item_consumption
from app.services.feo_planned_item_amount import effective_plan_unit_price
from app.services.price_freshness import (
    evaluate as evaluate_freshness,
    load_context as load_freshness_context,
)
from app.services.product_snapshot import resolve_photo_url
from app.services.text_match import (
    SCORE_SUGGEST,
    is_exact_match,
    normalize,
    similarity as text_similarity,
    stem,
    tokenize,
)

_BY_TYPE_MIN_WORD_LEN = 4
_BY_NAME_LIMIT = 8
_NAME_POOL_FETCH_LIMIT = 40


def _price_recency_sort_value(price_updated_at_iso: Optional[str]) -> float:
    """«Свежая цена» как тай-брейкер сортировки by_name (меньше — выше в списке)."""
    if not price_updated_at_iso:
        return float("inf")
    try:
        from datetime import datetime as _dt
        return -_dt.fromisoformat(price_updated_at_iso).timestamp()
    except (ValueError, TypeError):
        return float("inf")


def _candidate_from_type_row(row, score_value: float, freshness_ctx) -> dict:
    """Candidate-shape как в _score_product_candidates из лёгкого column-select."""
    return {
        "product_id": row.id,
        "name": row.name,
        "price": float(row.price) if row.price is not None else None,
        "score": round(score_value, 4),
        "description": row.description,
        "photo_url": resolve_photo_url(row.photo_url, row.has_bytea_photo, row.id),
        "item_type": row.product_type,
        "category": row.category,
        "product_type": row.product_type,
        "unit": row.unit,
        "price_updated_at": row.price_updated_at.isoformat() if row.price_updated_at else None,
        "price_source": row.price_source,
        "price_source_ref": row.price_source_ref,
        "price_freshness": evaluate_freshness(row, freshness_ctx),
    }


async def build_plan_to_wish_candidates(
    db: AsyncSession,
    planned_item_ids: list[int],
    limit: int,
) -> list[dict]:
    """POST /feo-planned-items/plan-to-wish/candidates."""
    if not planned_item_ids:
        return []
    limit = max(1, min(limit or 6, 50))

    rows = (await db.execute(
        select(FeoPlannedItem, FeoCategory)
        .join(FeoCategory, FeoCategory.id == FeoPlannedItem.feo_category_id)
        .where(FeoPlannedItem.id.in_(planned_item_ids))
    )).all()
    by_id: dict[int, tuple[FeoPlannedItem, FeoCategory]] = {pi.id: (pi, cat) for pi, cat in rows}
    ordered_ids = [iid for iid in planned_item_ids if iid in by_id]
    if not ordered_ids:
        return []

    consumption = await planned_item_consumption(db, ordered_ids)

    from app.routers.purchase_budget import PLANNED_STATUSES

    link_rows = (await db.execute(
        select(
            PurchaseItem.feo_planned_item_id,
            PurchaseItem.purchase_id,
            func.coalesce(func.sum(PurchaseItem.quantity), 0).label("qty"),
        )
        .join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .where(PurchaseItem.feo_planned_item_id.in_(ordered_ids))
        .where(Purchase.status.in_(list(PLANNED_STATUSES)))
        .where(Purchase.stopped_at.is_(None))
        .group_by(PurchaseItem.feo_planned_item_id, PurchaseItem.purchase_id)
    )).all()

    purchase_ids = {r.purchase_id for r in link_rows}
    purchases_by_id: dict[int, Purchase] = {}
    if purchase_ids:
        purchases_by_id = {
            p.id: p for p in (await db.execute(
                select(Purchase).where(Purchase.id.in_(purchase_ids))
            )).scalars().all()
        }

    initiator_ids = {
        (p.service_note_by if p.service_note_by is not None else p.assigned_user_id)
        for p in purchases_by_id.values()
        if (p.service_note_by is not None or p.assigned_user_id is not None)
    }
    users_by_id: dict[int, User] = {}
    if initiator_ids:
        users_by_id = {
            u.id: u for u in (await db.execute(
                select(User).where(User.id.in_(initiator_ids))
            )).scalars().all()
        }

    linked_by_item: dict[int, list[dict]] = {}
    for r in link_rows:
        p = purchases_by_id.get(r.purchase_id)
        if p is None:
            continue
        initiator_id = p.service_note_by if p.service_note_by is not None else p.assigned_user_id
        initiator = users_by_id.get(initiator_id) if initiator_id is not None else None
        linked_by_item.setdefault(r.feo_planned_item_id, []).append({
            "purchase_id": p.id,
            "purchase_number": p.purchase_number,
            "registry_number": p.registry_number,
            "status": p.status,
            "status_label": STATUS_LABELS.get(p.status, p.status),
            "quantity": float(r.qty or 0),
            "initiator_user_id": initiator_id,
            "initiator_name": (initiator.full_name if initiator else None),
        })

    from app.routers.products_match import _score_product_candidates

    names = [by_id[iid][0].name or "" for iid in ordered_ids]
    name_results = await _score_product_candidates(
        db, org_id=None, queries=names, limit=_NAME_POOL_FETCH_LIMIT, prefix=False, active_only=True,
    )
    name_results_by_index = {i: r for i, r in enumerate(name_results)}

    type_rows = (await db.execute(
        select(
            Product.id, Product.name, Product.price, Product.description,
            Product.photo_url,
            (Product.photo_size.isnot(None)).label("has_bytea_photo"),
            Product.product_type, Product.category, Product.unit,
            Product.price_updated_at, Product.price_source, Product.price_source_ref,
            Product.price_ttl_days, Product.item_kind,
        )
        .where(Product.is_active.is_(True))
        .where(Product.product_type.isnot(None))
        .where(Product.product_type != "")
    )).all()
    products_by_type_norm: dict[str, list] = {}
    for prod in type_rows:
        raw_type = prod.product_type or ""
        key = normalize(raw_type)
        stem_key = " ".join(stem(t) for t in tokenize(raw_type))
        for k in {key, stem_key}:
            if k:
                products_by_type_norm.setdefault(k, []).append(prod)

    freshness_ctx = await load_freshness_context(db, org_id=None)

    out: list[dict] = []
    for idx, iid in enumerate(ordered_ids):
        planned, cat = by_id[iid]
        cons = consumption.get(iid, {"used": 0.0, "used_qty": 0.0, "linked_purchase_ids": []})

        plan_quantity = planned.quantity
        residual_quantity = None
        if plan_quantity is not None:
            residual_quantity = max(plan_quantity - Decimal(str(cons["used_qty"] or 0)), Decimal("0"))
        residual_amount = None
        if planned.amount is not None:
            residual_amount = max(planned.amount - Decimal(str(cons["used"] or 0)), Decimal("0"))

        item_name = planned.name or ""

        name_res = name_results_by_index.get(idx, {"candidates": []})
        cands = name_res["candidates"]
        exact = None
        rest = cands
        exact_idx = next(
            (i for i, c in enumerate(cands) if normalize(item_name) == normalize(c["name"])),
            None,
        )
        if exact_idx is None and cands and is_exact_match(item_name, cands[0]["name"], cands[0]["score"]):
            exact_idx = 0
        if exact_idx is not None:
            exact = cands[exact_idx]
            exact["score"] = 1.0
            rest = cands[:exact_idx] + cands[exact_idx + 1:]

        exact_product_id = exact["product_id"] if exact else None
        name_norm = normalize(item_name)
        item_tokens = tokenize(item_name)
        stem_phrase = " ".join(stem(t) for t in item_tokens)
        match_targets = {
            t for t in (
                {name_norm, stem_phrase}
                | {t for t in item_tokens if len(t) >= _BY_TYPE_MIN_WORD_LEN}
                | {stem(t) for t in item_tokens if len(t) >= _BY_TYPE_MIN_WORD_LEN or len(stem(t)) >= 3}
            ) if t
        }

        type_matched_products: list = []
        seen_type_ids: set[int] = set()
        for target in match_targets:
            for prod in products_by_type_norm.get(target, []):
                if prod.id == exact_product_id or prod.id in seen_type_ids:
                    continue
                seen_type_ids.add(prod.id)
                type_matched_products.append(prod)
        type_matched_candidates: dict[int, dict] = {
            prod.id: _candidate_from_type_row(prod, text_similarity(item_name, prod.name or ""), freshness_ctx)
            for prod in type_matched_products
        }

        merged_pool_by_id: dict[int, dict] = {}
        for c in rest:
            if c["score"] >= SCORE_SUGGEST:
                c["score"] = round(text_similarity(item_name, c["name"]), 4)
                merged_pool_by_id[c["product_id"]] = c
        for pid, c in type_matched_candidates.items():
            merged_pool_by_id.setdefault(pid, c)

        merged_pool = list(merged_pool_by_id.values())
        merged_pool.sort(key=lambda c: (
            -c["score"],
            _price_recency_sort_value(c.get("price_updated_at")),
            c.get("name") or "",
        ))
        by_name = merged_pool[:_BY_NAME_LIMIT]

        used_product_ids = {c["product_id"] for c in ([exact] if exact else []) + by_name}

        by_type_products = [p for p in type_matched_products if p.id not in used_product_ids]
        by_type_products.sort(key=lambda p: (
            -type_matched_candidates[p.id]["score"],
            bool((type_matched_candidates[p.id].get("price_freshness") or {}).get("is_stale")),
            (p.name or "").lower(),
        ))
        by_type = [type_matched_candidates[p.id] for p in by_type_products[:limit]]

        out.append({
            "planned_item_id": planned.id,
            "name": planned.name,
            "unit": planned.unit,
            "feo_category_id": cat.id,
            "feo_category_name": cat.name,
            "plan_quantity": plan_quantity,
            "plan_unit_price": effective_plan_unit_price(planned),
            "plan_amount": planned.amount,
            "used_quantity": Decimal(str(cons["used_qty"] or 0)),
            "residual_quantity": residual_quantity,
            "residual_amount": residual_amount,
            "linked_purchases": linked_by_item.get(iid, []),
            "exact": exact,
            "by_name": by_name,
            "by_type": by_type,
        })

    return out
