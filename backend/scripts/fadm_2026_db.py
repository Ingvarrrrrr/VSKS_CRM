"""Запись субсидии «ФАДМ 2026 - финал» в БД и адаптер прогноза по распарсенной базе."""
from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.services.forecast_engine import (
    _match_and_calculate_leaf,
    build_forecast_response,
    rollup_forecast_groups,
    round2,
)
from app.services.forecast_excel import build_forecast_excel
from app.services.forecast_history import HistoricalProfileData, _copy_sub_cat_store, _last_active_idx
from app.services.forecast_parsers import parse_fadm_excel
from app.services.semantic_embedder import classify_feo_item
from scripts.fadm_2026_parse_helpers import cat_key


def build_historical_profile_from_parsed(
    parsed: Dict[str, Any],
    *,
    subsidy_id: int = 1,
    subsidy_name: str = "ФАДМ 2026 - финал",
    year: int = 2026,
    base_override: Optional[Dict[str, Any]] = None,
) -> HistoricalProfileData:
    """Преобразует результат parse_goodsservice_sheet в HistoricalProfileData для forecast_engine."""
    total_planned = float(
        (base_override or {}).get("confirmed_total")
        or (parsed.get("summary") or {}).get("total_planned")
        or 0.0
    )
    data = HistoricalProfileData(
        subsidies=[{
            "id": subsidy_id, "name": subsidy_name, "year": year,
            "weight": 1.0, "budget": total_planned,
        }],
        subsidy_budgets={subsidy_id: total_planned},
    )

    type_weights: Dict[int, Dict[str, float]] = {}
    for pur in parsed.get("purchases") or []:
        cid = int(pur["feo_category_id"])
        raw_t = str(pur.get("item_type") or "").lower()
        tk = "goods" if raw_t in ("goods", "товар") else ("services" if raw_t in ("services", "услуга", "работа") else None)
        if tk:
            amt = max(float(pur.get("contracting_amount") or pur.get("planned_amount") or 1.0), 1.0)
            b = type_weights.setdefault(cid, {})
            b[tk] = b.get(tk, 0.0) + amt

    c_map: Dict[int, List[float]] = {}
    p_map: Dict[int, List[float]] = {}
    cat_children: Dict[int, List[int]] = {}
    type_c: Dict[str, List[float]] = {"goods": [0.0] * 12, "services": [0.0] * 12, "payroll": [0.0] * 12, "other": [0.0] * 12}
    type_p: Dict[str, List[float]] = {"goods": [0.0] * 12, "services": [0.0] * 12, "payroll": [0.0] * 12, "other": [0.0] * 12}
    type_b: Dict[str, float] = {"goods": 0.0, "services": 0.0, "payroll": 0.0, "other": 0.0}

    for cat in parsed["categories"]:
        cid = int(cat["id"])
        pid = cat.get("parent_id")
        if pid is not None:
            cat_children.setdefault(int(pid), []).append(cid)
        if cat.get("is_payroll"):
            ct = "payroll"
        elif type_weights.get(cid):
            ct = max(type_weights[cid].items(), key=lambda kv: kv[1])[0]
        else:
            ct, _ = classify_feo_item(cat["name"])
        c_budget = float(cat.get("planned_budget") or 0.0)
        data.category_types[cid] = ct
        data.category_budgets[cid] = c_budget

        meta = {
            "id": cid,
            "subsidy_id": subsidy_id,
            "year": year,
            "parent_id": int(pid) if pid is not None else None,
            "level": int(cat.get("level") or 1),
            "name": cat["name"],
            "full_name": cat["full_name"],
            "description": "",
            "code": cat.get("code") or "",
            "is_payroll": bool(cat.get("is_payroll")),
            "item_type": ct,
            "budget": c_budget,
        }
        data.category_meta[cid] = meta
        data.candidates.append(meta)
        h = parsed["history_by_category"].get(cid)
        if h:
            if sum(h["contracting_months"]) > 0:
                c_map[cid] = list(h["contracting_months"])
            if sum(h["payment_months"]) > 0:
                p_map[cid] = list(h["payment_months"])

    for cat in parsed["categories"]:
        cid = int(cat["id"])
        ch_ids = cat_children.get(cid, [])
        c_budget = float(cat.get("planned_budget") or 0.0)
        if ch_ids:
            ch_b = sum(float(parsed["categories"][ch - 1].get("planned_budget") or 0.0) for ch in ch_ids)
            own_b = max(0.0, round2(c_budget - ch_b))
        else:
            own_b = c_budget
        ct = data.category_types[cid]
        type_b[ct] = type_b.get(ct, 0.0) + own_b

    direct_c: Dict[int, List[float]] = {}
    direct_p: Dict[int, List[float]] = {}
    for cat in parsed["categories"]:
        cid = int(cat["id"])
        ch_ids = cat_children.get(cid, [])
        c_arr = c_map.get(cid, [0.0] * 12)
        p_arr = p_map.get(cid, [0.0] * 12)
        if ch_ids:
            ch_c = [sum(c_map.get(ch, [0.0] * 12)[m] for ch in ch_ids) for m in range(12)]
            ch_p = [sum(p_map.get(ch, [0.0] * 12)[m] for ch in ch_ids) for m in range(12)]
            rem_c = [max(0.0, round2(c_arr[m] - ch_c[m])) for m in range(12)]
            rem_p = [max(0.0, round2(p_arr[m] - ch_p[m])) for m in range(12)]
        else:
            rem_c = list(c_arr)
            rem_p = list(p_arr)
        ct = data.category_types[cid]
        if sum(rem_c) > 0:
            direct_c[cid] = rem_c
            for m in range(12):
                type_c[ct][m] += rem_c[m]
        if sum(rem_p) > 0:
            direct_p[cid] = rem_p
            for m in range(12):
                type_p[ct][m] += rem_p[m]

    data.direct_contracting_by_sub_cat = _copy_sub_cat_store({subsidy_id: direct_c})
    data.direct_payment_by_sub_cat = _copy_sub_cat_store({subsidy_id: direct_p})

    if base_override and base_override.get("plan_by_type"):
        type_b["goods"] = float(base_override["plan_by_type"].get("goods") or 0.0)
        type_b["services"] = float(base_override["plan_by_type"].get("services") or 0.0)
    if base_override and base_override.get("c_by_type"):
        type_c["goods"] = list(base_override["c_by_type"]["goods"])
        type_c["services"] = list(base_override["c_by_type"]["services"])
    if base_override and base_override.get("p_by_type"):
        type_p["goods"] = list(base_override["p_by_type"]["goods"])
        type_p["services"] = list(base_override["p_by_type"]["services"])

    cat_type_amts: Dict[int, Dict[str, float]] = {}
    if base_override and base_override.get("cat_type_amounts"):
        cat_type_amts = {
            int(k): {"goods": float(v.get("goods") or 0.0), "services": float(v.get("services") or 0.0)}
            for k, v in base_override["cat_type_amounts"].items()
        }
    else:
        for pur in parsed.get("purchases") or []:
            cid = int(pur["feo_category_id"])
            raw_t = str(pur.get("item_type") or "").lower()
            tk = "goods" if raw_t in ("goods", "товар") else ("services" if raw_t in ("services", "услуга", "работа") else None)
            if tk:
                amt = float(pur.get("contracting_amount") or pur.get("planned_amount") or 0.0)
                if amt > 0:
                    b = cat_type_amts.setdefault(cid, {"goods": 0.0, "services": 0.0})
                    b[tk] += amt
        for cat in sorted(parsed["categories"], key=lambda x: int(x.get("level") or 1), reverse=True):
            cid = int(cat["id"])
            ch_ids = cat_children.get(cid, [])
            if ch_ids and cid not in cat_type_amts:
                g_s = sum(cat_type_amts[ch]["goods"] for ch in ch_ids if ch in cat_type_amts)
                s_s = sum(cat_type_amts[ch]["services"] for ch in ch_ids if ch in cat_type_amts)
                if g_s + s_s > 0:
                    cat_type_amts[cid] = {"goods": g_s, "services": s_s}

    data.cat_type_amounts_by_sub[subsidy_id] = cat_type_amts
    data.contracting_by_sub_cat[subsidy_id] = c_map
    data.payment_by_sub_cat[subsidy_id] = p_map
    data.type_contracting_by_sub[subsidy_id] = type_c
    data.type_payment_by_sub[subsidy_id] = type_p
    data.type_budgets_by_sub[subsidy_id] = type_b
    data.last_active_contract_month[subsidy_id] = _last_active_idx(c_map)
    data.last_active_payment_month[subsidy_id] = _last_active_idx(p_map)
    return data


def generate_forecast_from_goodsservice(
    fadm_target_bytes: bytes,
    parsed_history: Dict[str, Any],
    *,
    target_year: int = 2027,
    forecast_name: str = "Эталонный прогноз ФАДМ 2027 (по базе 2026)",
    exclude_payroll: bool = True,
) -> Tuple[Dict[str, Any], bytes]:
    """Строит сквозной прогноз (BudgetForecastItem + semantic_embedder + Excel 3 листа) без БД."""
    from app.models.budget_forecast import BudgetForecast, BudgetForecastItem

    parsed_plan = parse_fadm_excel(fadm_target_bytes, target_year=target_year)
    now = dt.datetime.now(dt.timezone.utc)
    forecast = BudgetForecast(
        id=1,
        org_id=1,
        created_by_id=1,
        name=forecast_name,
        target_year=target_year,
        source_type="fadm_excel",
        source_subsidy_ids=[1],
        year_weights={str(parsed_history["summary"]["target_year"]): 1.0},
        exclude_payroll=exclude_payroll,
        created_at=now,
        updated_at=now,
    )
    history = build_historical_profile_from_parsed(
        parsed_history,
        subsidy_id=1,
        subsidy_name=parsed_history["summary"]["subsidy_name"],
        year=parsed_history["summary"]["target_year"],
    )

    temp_to_id: Dict[str, int] = {}
    items: List[BudgetForecastItem] = []
    for idx, raw_it in enumerate(parsed_plan["items"], start=1):
        p_tid = raw_it.get("parent_temp_id")
        parent_id = temp_to_id.get(str(p_tid)) if p_tid else None
        it = BudgetForecastItem(
            id=idx,
            forecast_id=1,
            parent_id=parent_id,
            sort_order=int(raw_it.get("sort_order") or idx),
            code=raw_it.get("code"),
            name=str(raw_it.get("name") or f"Строка {idx}"),
            level=int(raw_it.get("level") or 1),
            is_group=bool(raw_it.get("is_group")),
            item_type=raw_it.get("item_type") or "other",
            annual_plan=Decimal(str(round2(float(raw_it.get("annual_plan") or 0)))),
            mode=raw_it.get("default_mode") or "history",
            matched_category_ids=[],
            matched_category_names=[],
            contracting_months=[0.0] * 12,
            payment_months=[0.0] * 12,
            raw_note=raw_it.get("raw_note"),
        )
        if raw_it.get("temp_id"):
            temp_to_id[str(raw_it["temp_id"])] = idx
        items.append(it)

    for it in items:
        if not it.is_group:
            _match_and_calculate_leaf(it, history, {}, exclude_payroll=exclude_payroll, rematch=False)
    rollup_forecast_groups(items, exclude_payroll=exclude_payroll)
    bundle = build_forecast_response(
        forecast, items, source_subsidies=history.subsidies, history=history
    )
    xlsx_bytes = build_forecast_excel(bundle)
    return bundle, xlsx_bytes


async def import_to_db(parsed: Dict[str, Any], *, name: str, year: int) -> Dict[str, Any]:
    """Идемпотентная запись субсидии, дерева ФЭО, контрагентов, договоров, закупок и оплат в БД."""
    from sqlalchemy import delete, func, select
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    from app.models.contract import Contract
    from app.models.contractor import Contractor
    from app.models.feo_category import FeoCategory
    from app.models.payment import Payment
    from app.models.purchase import Purchase
    from app.models.purchase_item import PurchaseItem
    from app.models.subsidy import Subsidy

    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL не задан для записи в БД")

    engine = create_async_engine(db_url, echo=False)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    try:
        async with session_factory() as db:
            existing = (
                await db.execute(select(Subsidy).where(Subsidy.name == name, Subsidy.year == year))
            ).scalar_one_or_none()
            if existing is None:
                subsidy = Subsidy(
                    name=name,
                    year=year,
                    status="approved",
                    budget=parsed["summary"]["total_planned"],
                    calculated_budget=parsed["summary"]["total_planned"],
                    agreement_number="091-10-2026-008",
                    is_sandbox=False,
                )
                db.add(subsidy)
                await db.flush()
            else:
                subsidy = existing
                subsidy.budget = parsed["summary"]["total_planned"]
                subsidy.calculated_budget = parsed["summary"]["total_planned"]
                p_ids_subq = select(Purchase.id).where(Purchase.subsidy_id == subsidy.id)
                await db.execute(delete(Payment).where(Payment.purchase_id.in_(p_ids_subq)))
                await db.execute(delete(PurchaseItem).where(PurchaseItem.purchase_id.in_(p_ids_subq)))
                await db.execute(delete(Purchase).where(Purchase.subsidy_id == subsidy.id))
                await db.execute(delete(Contract).where(Contract.subsidy_id == subsidy.id))
                await db.execute(delete(FeoCategory).where(FeoCategory.subsidy_id == subsidy.id))
                await db.flush()

            cat_db_map: Dict[int, int] = {}
            for lvl in (1, 2, 3):
                for idx, cat in enumerate(parsed["categories"], start=1):
                    if cat["level"] != lvl:
                        continue
                    db_cat = FeoCategory(
                        subsidy_id=subsidy.id,
                        parent_id=cat_db_map.get(cat["parent_id"]) if cat["parent_id"] else None,
                        level=lvl,
                        sort_order=idx,
                        name=cat["name"][:500],
                        is_active=True,
                        budget=Decimal(str(round2(cat["planned_budget"]))),
                        is_payroll=bool(cat["is_payroll"]),
                    )
                    db.add(db_cat)
                    await db.flush()
                    cat_db_map[cat["id"]] = db_cat.id

            contractor_cache: Dict[str, int] = {}

            async def resolve_contractor(c_name: str, c_inn: Optional[str]) -> int:
                cache_k = c_inn or cat_key(c_name)
                if cache_k in contractor_cache:
                    return contractor_cache[cache_k]
                row = None
                if c_inn:
                    row = (
                        await db.execute(select(Contractor).where(func.trim(Contractor.inn) == c_inn))
                    ).scalars().first()
                if row is None:
                    row = (
                        await db.execute(
                            select(Contractor).where(func.lower(Contractor.name) == c_name.strip().lower())
                        )
                    ).scalars().first()
                if row is None:
                    row = Contractor(name=c_name[:500], inn=c_inn)
                    db.add(row)
                    await db.flush()
                contractor_cache[cache_k] = row.id
                return row.id

            contract_cache: Dict[Tuple[str, str], int] = {}
            created_purchases = 0
            created_items = 0
            created_payments = 0

            for pur in parsed["purchases"]:
                c_id = await resolve_contractor(pur["contractor_name"], pur["contractor_inn"])
                db_cat_id = cat_db_map.get(pur["feo_category_id"])
                db_contract_id: Optional[int] = None
                if pur["contract_number"] or pur["contract_type"] != "single":
                    ck = (pur["contract_group_key"][0], pur["contract_group_key"][1])
                    if ck not in contract_cache:
                        c_obj = Contract(
                            number=(pur["contract_number"] or f"ВРЕМ-{pur['purchase_no_raw']}")[:100],
                            date=pur["contract_date"],
                            contract_type=pur["contract_type"],
                            contractor_id=c_id,
                            subsidy_id=subsidy.id,
                            subject=pur["subject"],
                            max_amount=Decimal(str(pur["framework_limit"])) if pur["framework_limit"] else None,
                            status="active",
                        )
                        db.add(c_obj)
                        await db.flush()
                        contract_cache[ck] = c_obj.id
                    db_contract_id = contract_cache[ck]

                c_dt = pur["contract_date"]
                if (not c_dt or c_dt.year != year) and pur["contracting_month"]:
                    c_dt = dt.date(year, pur["contracting_month"], 1)

                p_obj = Purchase(
                    row_number=pur["row_number"],
                    purchase_number=pur["purchase_number"],
                    order_number=pur["order_number"],
                    feo_category_id=db_cat_id,
                    item_type=pur["item_type"],
                    item_name=pur["item_name"],
                    contractor_id=c_id,
                    planned_total_price=Decimal(str(pur["planned_amount"])),
                    confirmed=pur["confirmed"],
                    final_total_amount=Decimal(str(pur["planned_amount"])),
                    contract_price=Decimal(str(pur["contracting_amount"])) if pur["contracting_amount"] > 0 else None,
                    contract_id=db_contract_id,
                    subsidy_id=subsidy.id,
                    status=pur["status"],
                    contract_number=pur["contract_number"],
                    contract_date=c_dt,
                    order_date=c_dt,
                    subject=pur["subject"],
                    payment_doc_number=pur["payment_doc_number"],
                    payment_doc_date=pur["payment_date"],
                    payment_amount=Decimal(str(pur["payment_amount"])) if pur["payment_amount"] > 0 else None,
                    purchase_contract_type=pur["contract_type"],
                    commitment_quarter=pur["commitment_quarter"],
                    planned_payment_month=pur["planned_payment_month"],
                    source_key=pur["source_key"],
                )
                db.add(p_obj)
                await db.flush()
                created_purchases += 1

                for it in pur["items"]:
                    pi = PurchaseItem(
                        purchase_id=p_obj.id,
                        item_name=it["item_name"],
                        item_type=it["item_type"],
                        quantity=Decimal(str(it["quantity"])),
                        unit=it["unit"],
                        unit_price=Decimal(str(it["planned_unit_price"])),
                        total_price=Decimal(str(it["planned_total"])),
                        final_unit_price=Decimal(str(it["final_unit_price"])),
                        final_total=Decimal(str(it["final_total"])),
                        planned_quantity=Decimal(str(it["quantity"])),
                        planned_unit_price=Decimal(str(it["planned_unit_price"])),
                        planned_total=Decimal(str(it["planned_total"])),
                        feo_category_id=cat_db_map.get(it["feo_category_id"]),
                        contractor_id=c_id,
                        contractor_inn=pur["contractor_inn"],
                        contractor_name=pur["contractor_name"][:500],
                    )
                    db.add(pi)
                    created_items += 1

                    if it["payment_amount"] > 0:
                        pay_dt = it["payment_date"] or (
                            dt.date(year, it["payment_month"], 1) if it["payment_month"] else dt.date(year, 12, 1)
                        )
                        db.add(Payment(
                            contract_id=db_contract_id,
                            purchase_id=p_obj.id,
                            document_number=it["payment_doc_number"],
                            payment_purpose=it["payment_purpose"],
                            payment_date=pay_dt,
                            amount=Decimal(str(it["payment_amount"])),
                            matched_confirmed=True,
                            payment_source="manual",
                            confirmed_by_statement=True,
                        ))
                        created_payments += 1

            await db.commit()
            return {
                "subsidy_id": subsidy.id,
                "categories": len(cat_db_map),
                "purchases": created_purchases,
                "items": created_items,
                "payments": created_payments,
            }
    finally:
        await engine.dispose()
