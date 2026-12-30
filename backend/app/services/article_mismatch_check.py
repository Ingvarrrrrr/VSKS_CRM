"""Усиленная проверка соответствия статей расходов между выпиской (BankPayment)
и планом закупок (Purchase / FeoCategory).

ПРАВИЛО №6 (SSOT): вся логика сравнения кодов/типов делегируется в
app/services/subsidy_control_code_check.py (`check_statement_code_and_kind`,
`resolve_purchase_plan_code`, `resolve_purchase_feo_name`).
"""
from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_statement import BankPayment
from app.models.contractor import Contractor
from app.models.expense_code import ExpenseCode
from app.models.feo_category import FeoCategory
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.services.purchase_amounts import load_purchase_amounts
from app.services.subsidy_control_code_check import (
    check_statement_code_and_kind,
    resolve_purchase_feo_name,
    resolve_purchase_plan_code,
)

AMOUNT_TOL = Decimal("0.02")
_NO_CODE = "__NO_CODE__"
_QUOTES_RE = re.compile(r"""[«»"'„“]+""")


def _norm_contractor_name(val: Optional[str]) -> str:
    if not val:
        return ""
    cleaned = _QUOTES_RE.sub("", val.lower())
    return " ".join(cleaned.split())


def _contractor_matches(
    bp_inn: Optional[str],
    bp_name: Optional[str],
    contractor: Optional[Contractor],
) -> bool:
    if contractor is None:
        return False
    b_inn = (bp_inn or "").strip()
    c_inn = (contractor.inn or "").strip()
    if b_inn and c_inn:
        return b_inn == c_inn
    b_name = _norm_contractor_name(bp_name)
    c_name = _norm_contractor_name(contractor.name)
    if b_name and c_name:
        return b_name in c_name or c_name in b_name
    return False


def _dec(val: Any) -> Optional[Decimal]:
    if val is None:
        return None
    return val if isinstance(val, Decimal) else Decimal(str(val))


async def build_purchase_statement_mismatches(
    db: AsyncSession,
    purchases: list[Purchase],
) -> dict[int, dict[str, Any]]:
    """Пакетно (без N+1) вычисляет несоответствия статей расходов по подтверждённым
    выпиской платежам для списка закупок (реестр и карточка закупки).

    Возвращает {purchase_id: mismatch_dict} только для code_mismatch и kind_mismatch
    (plan_code_missing в реестр закупок не включается).
    """
    if not purchases:
        return {}
    purchase_ids = [p.id for p in purchases if getattr(p, "id", None) is not None]
    if not purchase_ids:
        return {}

    pay_rows = (await db.execute(
        select(Payment).where(
            Payment.purchase_id.in_(purchase_ids),
            Payment.confirmed_by_statement.is_(True),
            Payment.bank_payment_id.isnot(None),
        )
    )).scalars().all()
    if not pay_rows:
        return {}

    bp_ids = list({pay.bank_payment_id for pay in pay_rows if pay.bank_payment_id is not None})
    paid_purchase_ids = list({pay.purchase_id for pay in pay_rows if pay.purchase_id is not None})
    subsidy_ids = list({
        p.subsidy_id for p in purchases
        if getattr(p, "id", None) in paid_purchase_ids and getattr(p, "subsidy_id", None) is not None
    })

    bp_rows = (await db.execute(select(BankPayment).where(BankPayment.id.in_(bp_ids)))).scalars().all()
    bp_map = {bp.id: bp for bp in bp_rows}

    code_rows = (await db.execute(select(ExpenseCode))).scalars().all()
    code_map: dict[str, ExpenseCode] = {c.code: c for c in code_rows}

    feo_map: dict[int, FeoCategory] = {}
    if subsidy_ids:
        feo_rows = (await db.execute(
            select(FeoCategory).where(FeoCategory.subsidy_id.in_(subsidy_ids))
        )).scalars().all()
        feo_map = {c.id: c for c in feo_rows}

    purchase_items_map: dict[int, list[PurchaseItem]] = defaultdict(list)
    if paid_purchase_ids:
        pi_rows = (await db.execute(
            select(PurchaseItem).where(PurchaseItem.purchase_id.in_(paid_purchase_ids))
        )).scalars().all()
        for pi in pi_rows:
            purchase_items_map[pi.purchase_id].append(pi)

    pays_by_purchase: dict[int, list[Payment]] = defaultdict(list)
    for pay in pay_rows:
        pays_by_purchase[pay.purchase_id].append(pay)

    out: dict[int, dict[str, Any]] = {}
    for p in purchases:
        pays = pays_by_purchase.get(p.id)
        if not pays:
            continue
        pays_sorted = sorted(
            pays,
            key=lambda pay: (
                str(getattr(bp_map.get(pay.bank_payment_id), "payment_date", None) or ""),
                pay.id or 0,
            ),
        )
        mismatches: list[dict[str, Any]] = []
        for pay in pays_sorted:
            bp = bp_map.get(pay.bank_payment_id)
            if bp is None:
                continue
            res = check_statement_code_and_kind(
                bp, [p], purchase_items_map, feo_map, code_map,
            )
            status = res["code_check_status"]
            if status not in ("code_mismatch", "kind_mismatch"):
                continue
            stmt_code = res["bp_expense_code"]
            stmt_short = res["bp_expense_code_short"]
            meta = (code_map.get(stmt_code) if stmt_code else None) or (
                code_map.get(stmt_short) if stmt_short else None
            )
            mismatches.append({
                "status": status,
                "statement_code": stmt_code,
                "statement_code_short": stmt_short,
                "statement_expense_name": meta.name if meta else None,
                "plan_code": res["plan_code"],
                "plan_feo_name": res["plan_feo_name"],
                "payment_number": bp.payment_number,
                "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
                "message": res["code_check_message"],
            })

        if not mismatches:
            continue
        chosen = next((m for m in mismatches if m["status"] == "kind_mismatch"), mismatches[0])
        if len(mismatches) > 1:
            chosen = {**chosen, "mismatch_count": len(mismatches)}
        out[p.id] = chosen

    return out


async def enrich_payment_control_mismatches(
    db: AsyncSession,
    subsidy_id: int,
    rows: list[Any],
    executed_bps: list[BankPayment],
    purchase_map: dict[int, Purchase],
    all_subsidy_purchases: list[Purchase],
    matched_purchase_ids: set[int],
    code_map: dict[str, ExpenseCode],
    article_stat: dict[str, dict],
) -> dict[str, Any]:
    """Обогащает строки и статьи build_payment_control результатами проверки статей
    расходов и возвращает сводку `article_mismatches` с агрегированными потоками.
    """
    bp_map = {bp.id: bp for bp in executed_bps}

    feo_rows = (await db.execute(
        select(FeoCategory).where(FeoCategory.subsidy_id == subsidy_id)
    )).scalars().all()
    feo_map: dict[int, FeoCategory] = {c.id: c for c in feo_rows}

    all_pids = list({p.id for p in all_subsidy_purchases if p.id} | set(purchase_map.keys()))
    purchase_items_map: dict[int, list[PurchaseItem]] = defaultdict(list)
    if all_pids:
        pi_rows = (await db.execute(
            select(PurchaseItem).where(PurchaseItem.purchase_id.in_(all_pids))
        )).scalars().all()
        for pi in pi_rows:
            purchase_items_map[pi.purchase_id].append(pi)

    unpaid_purchases = [
        p for p in all_subsidy_purchases
        if p.id not in matched_purchase_ids
        and getattr(p, "stopped_at", None) is None
        and getattr(p, "status", None) != "split"
        and Decimal(str(getattr(p, "payment_amount", None) or 0)) <= AMOUNT_TOL
    ]

    has_not_reconciled = any(r.status == "not_reconciled" and r.bank_payment_ids for r in rows)
    contractor_map: dict[int, Contractor] = {}
    amounts_map: dict[int, Any] = {}
    if has_not_reconciled and unpaid_purchases:
        c_ids = list({p.contractor_id for p in unpaid_purchases if p.contractor_id})
        if c_ids:
            c_rows = (await db.execute(select(Contractor).where(Contractor.id.in_(c_ids)))).scalars().all()
            contractor_map = {c.id: c for c in c_rows}
        amounts_map = await load_purchase_amounts(db, [p.id for p in unpaid_purchases])

    for b in article_stat.values():
        b["mismatch_count"] = 0
        b["mismatch_total"] = Decimal(0)

    mismatch_count = 0
    mismatch_total = Decimal(0)
    plan_code_missing_count = 0
    plan_code_missing_total = Decimal(0)
    suspect_not_reconciled_count = 0
    suspect_not_reconciled_total = Decimal(0)
    flows_map: dict[tuple, dict[str, Any]] = {}

    for r in rows:
        if r.purchases and r.bank_payment_ids:
            bp = bp_map.get(r.bank_payment_ids[0])
            linked_purchases = [
                purchase_map[pd["id"]] for pd in r.purchases
                if isinstance(pd, dict) and pd.get("id") in purchase_map
            ]
            if bp is not None and linked_purchases:
                res = check_statement_code_and_kind(
                    bp, linked_purchases, purchase_items_map, feo_map, code_map,
                )
                r.code_check_status = res["code_check_status"]
                r.code_check_message = res["code_check_message"]
                r.plan_code = res["plan_code"]
                r.plan_feo_name = res["plan_feo_name"]
        elif r.status == "not_reconciled" and r.bank_payment_ids and not r.purchases:
            bp = bp_map.get(r.bank_payment_ids[0])
            if bp is not None and unpaid_purchases:
                bp_amt = Decimal(str(bp.amount or 0))
                matched_p: Optional[Purchase] = None
                for cand in unpaid_purchases:
                    ctr = contractor_map.get(cand.contractor_id) if cand.contractor_id else None
                    if not _contractor_matches(bp.payee_inn, bp.payee_name, ctr):
                        continue
                    pa = amounts_map.get(cand.id)
                    p_amt = pa.effective if pa is not None else None
                    if p_amt is None:
                        p_amt = _dec(cand.contract_price)
                    if p_amt is None:
                        p_amt = _dec(cand.planned_total_price)
                    if p_amt is not None and abs(bp_amt - p_amt) <= AMOUNT_TOL:
                        matched_p = cand
                        break
                if matched_p is not None:
                    p_plan_code = resolve_purchase_plan_code(matched_p, feo_map, code_map)
                    p_feo_name = resolve_purchase_feo_name(matched_p, feo_map)
                    code_disp = r.expense_code or "—"
                    r.code_check_status = "suspect_non_reconciled"
                    r.code_check_message = (
                        f"Платёж прошёл по несверяемой статье ({code_disp}), но совпадает "
                        f"по контрагенту и сумме с неоплаченной закупкой "
                        f"#{matched_p.registry_number or matched_p.id}"
                    )
                    r.suspect_purchase = {
                        "id": matched_p.id,
                        "registry_number": matched_p.registry_number,
                        "subject": matched_p.subject or matched_p.item_name,
                        "plan_code": p_plan_code,
                        "plan_feo_name": p_feo_name,
                    }

        row_amt = Decimal(str(r.amount or 0))
        status = r.code_check_status
        if status in ("code_mismatch", "kind_mismatch"):
            mismatch_count += 1
            mismatch_total += row_amt
            b = article_stat.get(r.expense_code or _NO_CODE)
            if b is not None:
                b["mismatch_count"] += 1
                b["mismatch_total"] += row_amt
            fkey = (r.plan_code, r.plan_feo_name, r.expense_code, r.expense_name, status)
            fb = flows_map.setdefault(fkey, {"count": 0, "total": Decimal(0)})
            fb["count"] += 1
            fb["total"] += row_amt
        elif status == "plan_code_missing":
            plan_code_missing_count += 1
            plan_code_missing_total += row_amt
        elif status == "suspect_non_reconciled":
            suspect_not_reconciled_count += 1
            suspect_not_reconciled_total += row_amt
            sp = r.suspect_purchase or {}
            fkey = (sp.get("plan_code"), sp.get("plan_feo_name"), r.expense_code, r.expense_name, status)
            fb = flows_map.setdefault(fkey, {"count": 0, "total": Decimal(0)})
            fb["count"] += 1
            fb["total"] += row_amt

    flows = [
        {
            "plan_code": k[0],
            "plan_feo_name": k[1],
            "statement_code": k[2],
            "statement_expense_name": k[3],
            "status": k[4],
            "count": v["count"],
            "total": float(v["total"]),
        }
        for k, v in flows_map.items()
    ]
    flows.sort(key=lambda f: f["total"], reverse=True)

    return {
        "mismatch_count": mismatch_count,
        "mismatch_total": float(mismatch_total),
        "plan_code_missing_count": plan_code_missing_count,
        "plan_code_missing_total": float(plan_code_missing_total),
        "suspect_not_reconciled_count": suspect_not_reconciled_count,
        "suspect_not_reconciled_total": float(suspect_not_reconciled_total),
        "flows": flows,
    }
