"""Визуальная двусторонняя сверка выписки с планом закупок субсидии
(упорядоченная выписка + контрольный лист + проверка 200=Услуга / 300=Товар).

ПРАВИЛО №6 (SSOT): переиспользует:
  - subsidy_scope_clause() — app/services/bank_payment_subsidy_scope.py
  - EXECUTED_STATUSES — app/services/bank_statement_parser.py
  - check_statement_code_and_kind(), payment_number_sort_key() —
    app/services/subsidy_control_code_check.py
  - resolve_sheet_ref() — app/services/purchase_sheet_ref.py
  - get_search_codes() — app/services/subsidy_payment_control.py (локальный импорт)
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
from app.models.subsidy import Subsidy
from app.services.bank_payment_subsidy_scope import subsidy_scope_clause
from app.services.bank_statement_parser import EXECUTED_STATUSES
from app.services.purchase_sheet_ref import resolve_sheet_ref
from app.services.subsidy_control_code_check import (  # noqa: F401
    KIND_LABELS,
    check_statement_code_and_kind,
    expected_kind_from_expense_code,
    extract_bp_expense_codes,
    normalize_payment_number,
    payment_number_sort_key,
    resolve_purchase_feo_name,
    resolve_purchase_kind,
    resolve_purchase_plan_code,
)

AMOUNT_TOL = Decimal("0.02")


def _split_doc_numbers(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    for part in re.split(r"[;,\n]+", str(raw)):
        cleaned = part.strip()
        if cleaned and cleaned not in ("-", "—"):
            out.append(cleaned)
    return out


def _contractors_conflict(
    bp_inn: Optional[str],
    bp_name: Optional[str],
    contractor: Optional[Contractor],
) -> Optional[str]:
    if contractor is None:
        return None
    c_inn = (contractor.inn or "").strip()
    b_inn = (bp_inn or "").strip()
    if b_inn and c_inn:
        if b_inn != c_inn:
            return f"ИНН контрагента не совпадает: в выписке {b_inn}, в плане {c_inn}"
        return None
    c_name = (contractor.name or "").strip().lower()
    b_name = (bp_name or "").strip().lower()
    if b_name and c_name and b_name not in c_name and c_name not in b_name:
        return f"Контрагент не совпадает: в выписке «{bp_name}», в плане «{contractor.name}»"
    return None


def _build_plan_payload(
    purchases: list[Purchase],
    plan_amount: Decimal,
    contractor_map: dict[int, Contractor],
    code_check: dict[str, Any],
) -> dict[str, Any]:
    first_p = purchases[0]
    first_c = contractor_map.get(first_p.contractor_id) if first_p.contractor_id else None
    return {
        "purchase_id": first_p.id,
        "registry_number": first_p.registry_number,
        "sheet_ref": resolve_sheet_ref(first_p),
        "subject": first_p.subject or first_p.item_name,
        "contractor_name": first_c.name if first_c else None,
        "contractor_inn": first_c.inn if first_c else None,
        "amount": float(plan_amount),
        "code": code_check.get("plan_code"),
        "feo_name": code_check.get("plan_feo_name"),
        "kind": code_check.get("plan_kind"),
        "kind_label": code_check.get("plan_kind_label"),
        "purchases": [
            {
                "id": p.id,
                "registry_number": p.registry_number,
                "sheet_ref": resolve_sheet_ref(p),
                "subject": p.subject or p.item_name,
            }
            for p in purchases
        ],
    }


def _build_statement_payload(bp: BankPayment, code_check: dict[str, Any], meta: Optional[ExpenseCode]) -> dict[str, Any]:
    return {
        "bank_payment_id": bp.id,
        "payment_number": bp.payment_number,
        "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
        "payee_name": bp.payee_name,
        "payee_inn": bp.payee_inn,
        "amount": float(bp.amount or 0),
        "purpose_text": bp.purpose_text,
        "expense_code": code_check["bp_expense_code"],
        "expense_code_short": code_check["bp_expense_code_short"],
        "expense_name": meta.name if meta else None,
        "expected_kind": code_check["bp_expected_kind"],
        "expected_kind_label": code_check["bp_expected_kind_label"],
    }


async def build_control_sheet(db: AsyncSession, subsidy: Subsidy) -> dict[str, Any]:
    """Двусторонняя сверка номеров платежей между упорядоченной выпиской
    и планом закупок субсидии.
    """
    from app.services.subsidy_payment_control import get_search_codes

    search_codes, _ = await get_search_codes(db, subsidy.id)
    code_rows = (await db.execute(select(ExpenseCode))).scalars().all()
    code_map: dict[str, ExpenseCode] = {c.code: c for c in code_rows}

    feo_rows = (await db.execute(select(FeoCategory).where(FeoCategory.subsidy_id == subsidy.id))).scalars().all()
    feo_map: dict[int, FeoCategory] = {c.id: c for c in feo_rows}

    bp_rows = (await db.execute(
        select(BankPayment)
        .where(subsidy_scope_clause(subsidy))
        .order_by(BankPayment.payment_date.asc(), BankPayment.id.asc())
    )).scalars().all()
    executed_bps = [bp for bp in bp_rows if (bp.status or "").upper().strip() in EXECUTED_STATUSES]

    all_purchases = (await db.execute(
        select(Purchase).where(Purchase.subsidy_id == subsidy.id, Purchase.stopped_at.is_(None))
    )).scalars().all()
    purchase_map: dict[int, Purchase] = {p.id: p for p in all_purchases}

    pay_rows = (await db.execute(
        select(Payment)
        .join(Purchase, Purchase.id == Payment.purchase_id)
        .where(Purchase.subsidy_id == subsidy.id)
    )).scalars().all()

    linked_by_bp: dict[int, list[Payment]] = defaultdict(list)
    payments_by_purchase: dict[int, list[Payment]] = defaultdict(list)
    unlinked_plan_entries: list[dict[str, Any]] = []
    for pay in pay_rows:
        payments_by_purchase[pay.purchase_id].append(pay)
        if pay.bank_payment_id is not None:
            linked_by_bp[pay.bank_payment_id].append(pay)
        elif (pay.document_number or "").strip():
            p_obj = purchase_map.get(pay.purchase_id)
            if p_obj is not None:
                unlinked_plan_entries.append({
                    "key": f"pay-{pay.id}",
                    "purchase": p_obj,
                    "payment_number": pay.document_number.strip(),
                    "payment_date": pay.payment_date.isoformat() if pay.payment_date else None,
                    "amount": Decimal(str(pay.amount or 0)),
                })

    for p in all_purchases:
        p_pays = payments_by_purchase.get(p.id, [])
        existing_nums = {
            normalize_payment_number(pay.document_number)
            for pay in p_pays
            if pay.document_number
        }
        for tok in _split_doc_numbers(p.payment_doc_number):
            norm_tok = normalize_payment_number(tok)
            if not norm_tok or norm_tok in existing_nums:
                continue
            existing_nums.add(norm_tok)
            amt = Decimal(str(p.payment_amount or p.contract_price or p.planned_total_price or 0))
            unlinked_plan_entries.append({
                "key": f"pdoc-{p.id}-{norm_tok}",
                "purchase": p,
                "payment_number": tok,
                "payment_date": p.payment_doc_date.isoformat() if p.payment_doc_date else None,
                "amount": amt,
            })

    other_bp_ids = [bp.id for bp in executed_bps if bp.id not in linked_by_bp]
    in_other_subsidy_ids: set[int] = set()
    if other_bp_ids:
        in_other_subsidy_ids = set((await db.execute(
            select(Payment.bank_payment_id)
            .join(Purchase, Purchase.id == Payment.purchase_id)
            .where(
                Payment.confirmed_by_statement.is_(True),
                Payment.bank_payment_id.in_(other_bp_ids),
                Purchase.subsidy_id != subsidy.id,
            )
        )).scalars().all())

    p_ids = list(purchase_map.keys())
    purchase_items_map: dict[int, list[PurchaseItem]] = defaultdict(list)
    if p_ids:
        pi_rows = (await db.execute(
            select(PurchaseItem).where(PurchaseItem.purchase_id.in_(p_ids))
        )).scalars().all()
        for pi in pi_rows:
            purchase_items_map[pi.purchase_id].append(pi)

    contractor_ids = {p.contractor_id for p in all_purchases if p.contractor_id}
    contractor_map: dict[int, Contractor] = {}
    if contractor_ids:
        c_rows = (await db.execute(
            select(Contractor).where(Contractor.id.in_(contractor_ids))
        )).scalars().all()
        contractor_map = {c.id: c for c in c_rows}

    plan_by_norm_num: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in unlinked_plan_entries:
        nnum = normalize_payment_number(entry["payment_number"])
        if nnum:
            plan_by_norm_num[nnum].append(entry)

    used_plan_keys: set[str] = set()
    out_rows: list[dict[str, Any]] = []

    for bp in executed_bps:
        linked = linked_by_bp.get(bp.id, [])
        if not linked and bp.id in in_other_subsidy_ids:
            continue

        meta = code_map.get(bp.expense_code) if bp.expense_code else None
        is_unknown = bp.expense_code is not None and meta is None
        search_this = True if (not bp.expense_code or is_unknown) else (bp.expense_code in search_codes)
        if not linked and not search_this:
            continue

        bp_amt = Decimal(str(bp.amount or 0))
        norm_bp_num = normalize_payment_number(bp.payment_number)

        if linked:
            linked_purchases: list[Purchase] = []
            seen_pids: set[int] = set()
            for pay in linked:
                p_obj = purchase_map.get(pay.purchase_id)
                if p_obj is not None and p_obj.id not in seen_pids:
                    seen_pids.add(p_obj.id)
                    linked_purchases.append(p_obj)

            plan_amt = sum((Decimal(str(pay.amount or 0)) for pay in linked), Decimal(0))
            diff_amt = bp_amt - plan_amt
            code_check = check_statement_code_and_kind(
                bp, linked_purchases, purchase_items_map, feo_map, code_map,
            )
            issues: list[str] = []
            if abs(diff_amt) > AMOUNT_TOL:
                issues.append(f"Расхождение суммы: {float(diff_amt):+.2f} ₽".replace(".", ","))
            for p_obj in linked_purchases:
                ctr = contractor_map.get(p_obj.contractor_id) if p_obj.contractor_id else None
                c_err = _contractors_conflict(bp.payee_inn, bp.payee_name, ctr)
                if c_err and c_err not in issues:
                    issues.append(c_err)
            if code_check["code_check_status"] in ("kind_mismatch", "code_mismatch", "plan_code_missing"):
                issues.append(code_check["code_check_message"])

            out_rows.append({
                "key": f"bp-{bp.id}",
                "status": "matched_warn" if issues else "matched_ok",
                "payment_number": bp.payment_number,
                "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
                "bank_payment_id": bp.id,
                "statement": _build_statement_payload(bp, code_check, meta),
                "plan": _build_plan_payload(linked_purchases, plan_amt, contractor_map, code_check) if linked_purchases else None,
                "diff_amount": float(diff_amt),
                "code_check_status": code_check["code_check_status"],
                "code_check_message": code_check["code_check_message"],
                "issues": issues,
            })
            continue

        paired_entry = None
        for cand in plan_by_norm_num.get(norm_bp_num, []):
            if cand["key"] not in used_plan_keys:
                paired_entry = cand
                used_plan_keys.add(cand["key"])
                break

        if paired_entry is not None:
            p_obj = paired_entry["purchase"]
            plan_amt = paired_entry["amount"]
            diff_amt = bp_amt - plan_amt
            code_check = check_statement_code_and_kind(
                bp, [p_obj], purchase_items_map, feo_map, code_map,
            )
            issues = ["Номер совпал с планом, но платёж не привязан к закупке (не подтверждён выпиской)"]
            if abs(diff_amt) > AMOUNT_TOL:
                issues.append(f"Расхождение суммы: {float(diff_amt):+.2f} ₽".replace(".", ","))
            ctr = contractor_map.get(p_obj.contractor_id) if p_obj.contractor_id else None
            c_err = _contractors_conflict(bp.payee_inn, bp.payee_name, ctr)
            if c_err:
                issues.append(c_err)
            if code_check["code_check_status"] in ("kind_mismatch", "code_mismatch", "plan_code_missing"):
                issues.append(code_check["code_check_message"])

            out_rows.append({
                "key": f"bp-{bp.id}",
                "status": "matched_warn",
                "payment_number": bp.payment_number,
                "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
                "bank_payment_id": bp.id,
                "statement": _build_statement_payload(bp, code_check, meta),
                "plan": _build_plan_payload([p_obj], plan_amt, contractor_map, code_check),
                "diff_amount": float(diff_amt),
                "code_check_status": code_check["code_check_status"],
                "code_check_message": code_check["code_check_message"],
                "issues": issues,
            })
        else:
            code_check = check_statement_code_and_kind(bp, [], purchase_items_map, feo_map, code_map)
            out_rows.append({
                "key": f"bp-{bp.id}",
                "status": "missing_in_plan",
                "payment_number": bp.payment_number,
                "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
                "bank_payment_id": bp.id,
                "statement": _build_statement_payload(bp, code_check, meta),
                "plan": None,
                "diff_amount": float(bp_amt),
                "code_check_status": "unlinked",
                "code_check_message": code_check["code_check_message"],
                "issues": ["Номер платежа есть в выписке, но отсутствует в плане закупок"],
            })

    for entry in unlinked_plan_entries:
        if entry["key"] in used_plan_keys:
            continue
        p_obj = entry["purchase"]
        plan_amt = entry["amount"]
        pk = resolve_purchase_kind(p_obj, purchase_items_map.get(p_obj.id, ()))
        pc = resolve_purchase_plan_code(p_obj, feo_map, code_map)
        stub_check = {
            "plan_code": pc,
            "plan_feo_name": resolve_purchase_feo_name(p_obj, feo_map),
            "plan_kind": pk,
            "plan_kind_label": KIND_LABELS.get(pk) if pk else None,
        }
        out_rows.append({
            "key": entry["key"],
            "status": "missing_in_statement",
            "payment_number": entry["payment_number"],
            "payment_date": entry["payment_date"],
            "bank_payment_id": None,
            "statement": None,
            "plan": _build_plan_payload([p_obj], plan_amt, contractor_map, stub_check),
            "diff_amount": float(-plan_amt),
            "code_check_status": "missing_in_statement",
            "code_check_message": "Номер платежа есть в плане закупок, но отсутствует в загруженной выписке",
            "issues": ["Номер платежа есть в плане закупок, но отсутствует в загруженной выписке"],
        })

    out_rows.sort(
        key=lambda r: (
            payment_number_sort_key(r["payment_number"]),
            r["payment_date"] or "",
            r["key"],
        )
    )

    return {
        "summary": {
            "statement_count": sum(1 for r in out_rows if r["statement"] is not None),
            "plan_count": sum(1 for r in out_rows if r["plan"] is not None),
            "matched_ok_count": sum(1 for r in out_rows if r["status"] == "matched_ok"),
            "matched_warn_count": sum(1 for r in out_rows if r["status"] == "matched_warn"),
            "code_mismatch_count": sum(
                1 for r in out_rows if r["code_check_status"] in ("code_mismatch", "kind_mismatch")
            ),
            "plan_code_missing_count": sum(
                1 for r in out_rows if r["code_check_status"] == "plan_code_missing"
            ),
            "missing_in_plan_count": sum(1 for r in out_rows if r["status"] == "missing_in_plan"),
            "missing_in_statement_count": sum(1 for r in out_rows if r["status"] == "missing_in_statement"),
            "statement_total": float(sum((r["statement"]["amount"] for r in out_rows if r["statement"]), 0.0)),
            "plan_total": float(sum((r["plan"]["amount"] for r in out_rows if r["plan"]), 0.0)),
        },
        "rows": out_rows,
    }
