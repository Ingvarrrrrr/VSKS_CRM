"""Лист «Выписка» субсидии — план .planning/quick/2026-10-06-statement-control/
PLAN.md, п.6: GET /api/subsidies/{id}/statement.

Все строки bank_payments, видные субсидии по правилу
app/services/bank_payment_subsidy_scope.py::subsidy_scope_clause (ВСЕ
статусы, не только исполненные — в отличие от контрольного листа
app/services/subsidy_payment_control.py, который смотрит только EXECUTED_STATUSES).
ПРАВИЛО №6 — видимость строки субсидии считается ровно тем же правилом, что и
везде, второй фильтр `BankPayment.subsidy_id == ...` здесь не заводится.
"""
from __future__ import annotations

from collections import defaultdict
import re
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_statement import BankPayment, BankStatementImport
from app.models.expense_code import ExpenseCode
from app.models.feo_category import FeoCategory
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy
from app.services.bank_payment_subsidy_scope import subsidy_scope_clause
from app.services.purchase_sheet_ref import resolve_sheet_ref
from app.services.subsidy_control_sheet import (
    check_statement_code_and_kind,
    payment_number_sort_key,
)


def resolve_payment_matched_kind(
    item_types: list[Optional[str]],
    expense_code: Optional[str],
    purpose_text: Optional[str],
    expense_kind: Optional[str] = None,
) -> str:
    """Определяет вид оплаченной закупки для цветовой подсветки строк выписки:
    'goods' — товары (зелёный цвет),
    'services' — услуги/работы (песочный цвет).
    """
    for it in item_types:
        low = (it or "").lower().strip()
        if low in ("товар", "товары", "goods"):
            return "goods"
        if low in ("услуга", "услуги", "работа", "работы", "services"):
            return "services"

    ek = (expense_kind or "").lower().strip()
    if ek in ("товар", "товары", "goods"):
        return "goods"
    if ek in ("услуга", "услуги", "работа", "работы", "services"):
        return "services"

    ec = str(expense_code or "").strip()
    if not ec and purpose_text:
        m = re.search(r";\s*(\d{4,})", purpose_text)
        if m:
            ec = m.group(1)
    if ec.startswith("03") or ec.startswith("300"):
        return "goods"
    if ec.startswith("02") or ec.startswith("200"):
        return "services"

    p_low = (purpose_text or "").lower()
    if any(
        w in p_low
        for w in (
            "закупка товаров",
            "поставка товар",
            "закупка мат",
            "основных средств",
            "запчаст",
            "шин",
            "оборудован",
        )
    ):
        return "goods"
    return "services"


async def build_statement_sheet(db: AsyncSession, subsidy: Subsidy) -> dict:
    bp_rows = (await db.execute(
        select(BankPayment).where(subsidy_scope_clause(subsidy))
    )).scalars().all()

    code_rows = (await db.execute(select(ExpenseCode))).scalars().all()
    code_map = {c.code: c for c in code_rows}

    pay_rows = []
    if bp_rows:
        pay_rows = (await db.execute(
            select(Payment)
            .join(Purchase, Purchase.id == Payment.purchase_id)
            .where(
                Purchase.subsidy_id == subsidy.id,
                Payment.bank_payment_id.in_([bp.id for bp in bp_rows]),
            )
        )).scalars().all()
    payments_by_bp: dict[int, list[Payment]] = defaultdict(list)
    for pay in pay_rows:
        payments_by_bp[pay.bank_payment_id].append(pay)

    purchase_ids = {pay.purchase_id for pay in pay_rows if pay.purchase_id}
    purchase_map: dict[int, Purchase] = {}
    purchase_items_map: dict[int, list[PurchaseItem]] = defaultdict(list)
    if purchase_ids:
        prows = (await db.execute(select(Purchase).where(Purchase.id.in_(purchase_ids)))).scalars().all()
        purchase_map = {p.id: p for p in prows}
        pi_rows = (await db.execute(select(PurchaseItem).where(PurchaseItem.purchase_id.in_(purchase_ids)))).scalars().all()
        for pi in pi_rows:
            purchase_items_map[pi.purchase_id].append(pi)

    feo_rows = (await db.execute(select(FeoCategory).where(FeoCategory.subsidy_id == subsidy.id))).scalars().all()
    feo_map: dict[int, FeoCategory] = {c.id: c for c in feo_rows}

    import_ids = {bp.import_id for bp in bp_rows if bp.import_id}
    import_map: dict[int, str] = {}
    if import_ids:
        irows = (await db.execute(
            select(BankStatementImport.id, BankStatementImport.file_name).where(
                BankStatementImport.id.in_(import_ids)
            )
        )).all()
        import_map = {r.id: r.file_name for r in irows}

    out_rows = []
    for bp in bp_rows:
        meta = code_map.get(bp.expense_code) if bp.expense_code else None
        raw_code = (bp.raw_json or {}).get("КОД РАСХОДОВ") or (bp.raw_json or {}).get("Код расходов")
        short_code = str(raw_code).strip() if raw_code else (str(bp.expense_code)[:4] if bp.expense_code else None)
        attached = []
        attached_purchases: list[Purchase] = []
        attached_item_types: list[Optional[str]] = []
        for pay in payments_by_bp.get(bp.id, []):
            p = purchase_map.get(pay.purchase_id)
            if p is None or p.subsidy_id != subsidy.id:
                continue
            attached_purchases.append(p)
            attached_item_types.append(p.item_type)
            attached.append({
                "purchase_id": p.id,
                "registry_number": p.registry_number,
                "sheet_ref": resolve_sheet_ref(p),
                "subject": p.subject or p.item_name,
                "item_type": p.item_type,
                "amount": float(pay.amount or 0),
            })
        code_check = check_statement_code_and_kind(
            bp,
            attached_purchases,
            purchase_items_map,
            feo_map,
            code_map,
        )
        matched_kind = (
            resolve_payment_matched_kind(
                attached_item_types,
                bp.expense_code,
                bp.purpose_text,
                meta.kind if meta else None,
            )
            if attached
            else None
        )
        out_rows.append({
            "id": bp.id,
            "payment_number": bp.payment_number,
            "payment_date": bp.payment_date.isoformat() if bp.payment_date else None,
            "status": bp.status,
            "payee_name": bp.payee_name,
            "payee_inn": bp.payee_inn,
            "amount": float(bp.amount or 0),
            "purpose_text": bp.purpose_text,
            "expense_code": bp.expense_code,
            "expense_code_short": short_code,
            "expense_name": meta.name if meta else None,
            "is_procurement": bool(meta.is_procurement) if meta else None,
            "basis_doc_text": bp.basis_doc_text,
            "basis_doc_number": bp.basis_doc_number,
            "basis_doc_date": bp.basis_doc_date.isoformat() if bp.basis_doc_date else None,
            "attached": attached,
            "matched_kind": matched_kind,
            "expected_kind": code_check["bp_expected_kind"],
            "expected_kind_label": code_check["bp_expected_kind_label"],
            "plan_code": code_check["plan_code"],
            "plan_kind": code_check["plan_kind"],
            "code_check_status": code_check["code_check_status"],
            "code_check_message": code_check["code_check_message"],
            "import_file_name": import_map.get(bp.import_id) if bp.import_id else None,
        })

    out_rows.sort(
        key=lambda r: (
            payment_number_sort_key(r["payment_number"]),
            r["payment_date"] or "",
            r["id"],
        )
    )
    return {"rows": out_rows, "count": len(out_rows)}
