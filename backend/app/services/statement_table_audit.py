"""Диагностика соотнесения «Таблица ↔ Выписка» в окне «Сверка» (subsidy payment-control).

ПРАВИЛО №5: < 350 строк.
ПРАВИЛО №6 (SSOT): использует extract_basis, basis_key, normalize_doc_number из
app.services.payment_basis и subsidy_scope_clause из app.services.bank_payment_subsidy_scope.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional, Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_statement import BankPayment
from app.models.contractor import Contractor
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.subsidy import Subsidy
from app.services.bank_payment_subsidy_scope import subsidy_scope_clause
from app.services.bank_statement_parser import EXECUTED_STATUSES
from app.services.historical_fact_import.payment_statement_audit import (
    extract_month_from_text,
    DuckPayment,
    RU_MONTH_NAMES,
)
from app.services.payment_basis import (
    extract_basis,
    basis_key,
    normalize_doc_number,
)


async def build_statement_table_audit(db: AsyncSession, subsidy_id: int) -> dict:
    """Проверяет соответствие табличных реквизитов платежей выписке BankPayment субсидии:
    - находит дубли реквизитов/оснований у периодических платежей одного контрагента;
    - находит неподтверждённые платежи с табличными реквизитами, отсутствующими в выписке;
    - подбирает свободные BankPayment жадно по месяцу/основанию (апрелю — апрельский акт, маю — майский).
    """
    subsidy = await db.get(Subsidy, subsidy_id)
    if not subsidy:
        return {
            "total_payments_checked": 0,
            "suspect_count": 0,
            "duplicates_count": 0,
            "mismatches_count": 0,
            "issues": [],
        }

    # 1. Загружаем все BankPayment субсидии
    bp_stmt = (
        select(BankPayment)
        .where(subsidy_scope_clause(subsidy))
        .order_by(BankPayment.payment_date.asc(), BankPayment.id.asc())
    )
    all_bps = (await db.execute(bp_stmt)).scalars().all()
    executed_bps = [bp for bp in all_bps if (bp.status or "").upper().strip() in EXECUTED_STATUSES]

    # Занятые bank_payment_id в этой субсидии
    attached_stmt = (
        select(Payment.bank_payment_id)
        .join(Purchase, Purchase.id == Payment.purchase_id)
        .where(
            Purchase.subsidy_id == subsidy_id,
            Payment.confirmed_by_statement.is_(True),
            Payment.bank_payment_id.isnot(None),
        )
    )
    attached_ids = set((await db.execute(attached_stmt)).scalars().all())
    free_bps = [bp for bp in executed_bps if bp.id not in attached_ids]

    # Карта исполненных BankPayment по (norm_doc_number, payment_date, amount)
    bp_exact_map: dict[tuple, list[BankPayment]] = {}
    for bp in executed_bps:
        norm_no = normalize_doc_number(bp.payment_number or "")
        dt_str = str(bp.payment_date) if bp.payment_date else ""
        amt = Decimal(str(bp.amount)) if bp.amount is not None else Decimal(0)
        bp_exact_map.setdefault((norm_no, dt_str, amt), []).append(bp)

    # 2. Загружаем платежи закупок субсидии
    stmt = (
        select(Payment, Purchase, Contractor)
        .join(Purchase, Purchase.id == Payment.purchase_id)
        .outerjoin(Contractor, Purchase.contractor_id == Contractor.id)
        .where(Purchase.subsidy_id == subsidy_id)
        .order_by(Purchase.id.asc(), Payment.id.asc())
    )
    rows = (await db.execute(stmt)).all()

    total_payments_checked = len(rows)
    issues: list[dict] = []
    used_suggested_bp_ids: set[int] = set()

    # Группировка платежей по контрагенту и сумме для выявления периодических дублей
    by_contractor_amount: dict[tuple, list[tuple[Payment, Purchase, Optional[Contractor]]]] = {}
    for pay, pur, ctr in rows:
        ctr_key = ctr.inn if (ctr and ctr.inn) else (ctr.name if ctr else f"pur_{pur.id}")
        amt = Decimal(str(pay.amount)) if pay.amount is not None else Decimal(0)
        by_contractor_amount.setdefault((ctr_key, amt), []).append((pay, pur, ctr))

    duplicates_count = 0
    mismatches_count = 0

    # 3. Выявление дублей среди периодических платежей
    for (ctr_key, amt), group_items in by_contractor_amount.items():
        if len(group_items) < 2 or amt <= 0:
            continue

        # Проверяем совпадение реквизитов платежа внутри группы
        doc_map: dict[str, list[tuple[Payment, Purchase, Optional[Contractor]]]] = {}
        basis_map: dict[str, list[tuple[Payment, Purchase, Optional[Contractor]]]] = {}

        for pay, pur, ctr in group_items:
            doc_no = normalize_doc_number(pay.document_number or "")
            if doc_no:
                doc_map.setdefault(doc_no, []).append((pay, pur, ctr))

            duck = DuckPayment(pay.payment_purpose)
            b = extract_basis(duck)
            bk = basis_key(duck)
            if b.kind and b.number:
                b_norm = f"{b.kind}:{normalize_doc_number(b.number)}"
                basis_map.setdefault(b_norm, []).append((pay, pur, ctr))
            elif bk:
                basis_map.setdefault(bk, []).append((pay, pur, ctr))

        # Оцениваем дубликаты
        for d_key, d_items in list(doc_map.items()) + list(basis_map.items()):
            uniq_items = {item[0].id: item for item in d_items}.values()
            if len(uniq_items) < 2:
                continue

            # Определяем, какой платёж соответствует своему месяцу
            def score_item(item: tuple[Payment, Purchase, Optional[Contractor]]) -> int:
                p, pur_obj, _ = item
                pur_month = extract_month_from_text(f"{pur_obj.subject or ''} {pur_obj.item_name or ''}")
                duck = DuckPayment(p.payment_purpose)
                b = extract_basis(duck)
                pay_month = extract_month_from_text(p.payment_purpose) or (b.date.month if b.date else None)
                if pur_month and pay_month and pur_month == pay_month:
                    return 10
                return 0

            scored = sorted(uniq_items, key=score_item, reverse=True)
            valid_item = scored[0]

            for dup_pay, dup_pur, dup_ctr in scored[1:]:
                if any(iss["payment_id"] == dup_pay.id and iss["kind"] == "duplicate_payment_details" for iss in issues):
                    continue

                duplicates_count += 1
                b_info = extract_basis(DuckPayment(dup_pay.payment_purpose))
                basis_lbl = b_info.label or dup_pay.basis_label or dup_pay.payment_purpose or "б/н"

                msg = (
                    f"Периодический платёж закупки №{dup_pur.id} дублирует реквизиты п/п №{dup_pay.document_number or '?'} "
                    f"(основание: {basis_lbl}) закупки №{valid_item[1].id}."
                )
                issues.append({
                    "purchase_id": dup_pur.id,
                    "registry_number": dup_pur.registry_number,
                    "purchase_name": dup_pur.subject or dup_pur.item_name,
                    "payment_id": dup_pay.id,
                    "contractor_name": dup_ctr.name if dup_ctr else None,
                    "contractor_inn": dup_ctr.inn if dup_ctr else None,
                    "amount": float(dup_pay.amount or 0),
                    "document_number": dup_pay.document_number,
                    "payment_date": dup_pay.payment_date.isoformat() if dup_pay.payment_date else None,
                    "payment_purpose": dup_pay.payment_purpose,
                    "basis_label": basis_lbl,
                    "kind": "duplicate_payment_details",
                    "message": msg,
                    "suggested_bank_payment": None,
                })

    # 4. Проверка неподтверждённых платежей и отсутствия в выписке
    for pay, pur, ctr in rows:
        if pay.confirmed_by_statement:
            continue
        if any(iss["payment_id"] == pay.id for iss in issues):
            continue

        doc_no = normalize_doc_number(pay.document_number or "")
        dt_str = str(pay.payment_date) if pay.payment_date else ""
        amt = Decimal(str(pay.amount)) if pay.amount is not None else Decimal(0)

        # Проверяем, существует ли платёжка в выписке
        exact_bps = bp_exact_map.get((doc_no, dt_str, amt), [])
        free_exact = [bp for bp in exact_bps if bp.id not in attached_ids]

        if not free_exact:
            mismatches_count += 1
            b_info = extract_basis(DuckPayment(pay.payment_purpose))
            basis_lbl = b_info.label or pay.basis_label or pay.payment_purpose or "б/н"
            if doc_no or pay.payment_date:
                kind = "unconfirmed_not_in_statement"
                msg = (
                    f"Неподтверждённый платёж с реквизитами таблицы (п/п №{pay.document_number or '?'} "
                    f"от {dt_str or '?'}) отсутствует среди свободных строк выписки."
                )
            else:
                kind = "unconfirmed_import_stub"
                msg = f"Неподтверждённый платёж закупки №{pur.id} ожидает привязки строки выписки."

            issues.append({
                "purchase_id": pur.id,
                "registry_number": pur.registry_number,
                "purchase_name": pur.subject or pur.item_name,
                "payment_id": pay.id,
                "contractor_name": ctr.name if ctr else None,
                "contractor_inn": ctr.inn if ctr else None,
                "amount": float(pay.amount or 0),
                "document_number": pay.document_number,
                "payment_date": dt_str or None,
                "payment_purpose": pay.payment_purpose,
                "basis_label": basis_lbl,
                "kind": kind,
                "message": msg,
                "suggested_bank_payment": None,
            })

    # 5. Жадно подбираем свободные BankPayment для выявленных проблемных платежей
    for iss in issues:
        pay_id = iss["payment_id"]
        pay_tuple = next((item for item in rows if item[0].id == pay_id), None)
        if not pay_tuple:
            continue
        pay, pur, ctr = pay_tuple
        row_amt = Decimal(str(pay.amount)) if pay.amount is not None else Decimal(0)
        c_inn = ctr.inn if ctr else None
        c_name = ctr.name.lower() if (ctr and ctr.name) else ""
        pur_month = extract_month_from_text(f"{pur.subject or ''} {pur.item_name or ''}")

        candidates: list[tuple[int, BankPayment]] = []
        for bp in free_bps:
            if bp.id in used_suggested_bp_ids:
                continue
            bp_amt = Decimal(str(bp.amount)) if bp.amount is not None else Decimal(0)
            if abs(bp_amt - row_amt) > Decimal("0.02"):
                continue

            bp_inn = str(bp.payee_inn or "").strip()
            bp_payee = str(bp.payee_name or "").strip().lower()
            inn_match = bool(c_inn and bp_inn and c_inn == bp_inn)
            name_match = bool(c_name and bp_payee and (c_name in bp_payee or bp_payee in c_name))
            if not (inn_match or name_match):
                continue

            bp_b = extract_basis(bp)
            bp_month = extract_month_from_text(bp.purpose_text) or (bp_b.date.month if bp_b.date else None)
            score = 0
            if pur_month and bp_month and pur_month == bp_month:
                score += 10
            if bp.payment_number != pay.document_number:
                score += 2
            candidates.append((score, bp))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            chosen_bp = candidates[0][1]
            used_suggested_bp_ids.add(chosen_bp.id)
            bp_b = extract_basis(chosen_bp)
            iss["suggested_bank_payment"] = {
                "id": chosen_bp.id,
                "payment_number": chosen_bp.payment_number,
                "payment_date": chosen_bp.payment_date.isoformat() if chosen_bp.payment_date else None,
                "amount": float(chosen_bp.amount or 0),
                "purpose_text": chosen_bp.purpose_text,
                "basis_label": bp_b.label or chosen_bp.purpose_text,
            }

    return {
        "total_payments_checked": total_payments_checked,
        "suspect_count": len(issues),
        "duplicates_count": duplicates_count,
        "mismatches_count": mismatches_count,
        "issues": issues,
    }
