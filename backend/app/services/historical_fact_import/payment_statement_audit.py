"""Аудит платёжных колонок таблицы при «Импорте факта».

ПРАВИЛО №5: < 350 строк.
ПРАВИЛО №6 (SSOT): переиспользует extract_basis, basis_key, normalize_doc_number
из app.services.payment_basis и extract_all_documents из app.services.bank_statement_parser_helpers.
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional, Any
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_statement import BankPayment
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.subsidy import Subsidy
from app.services.bank_payment_subsidy_scope import subsidy_scope_clause
from app.services.bank_statement_parser import EXECUTED_STATUSES
from app.services.bank_statement_parser_helpers import extract_all_documents
from app.services.payment_basis import (
    extract_basis,
    basis_key,
    normalize_doc_number,
    Basis,
)

RU_MONTHS_MAP = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма[еяй]": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}

RU_MONTH_NAMES = {
    1: "январь", 2: "февраль", 3: "март", 4: "апрель", 5: "май", 6: "июнь",
    7: "июль", 8: "август", 9: "сентябрь", 10: "октябрь", 11: "ноябрь", 12: "декабрь",
}

_MONTH_WORD_RE = re.compile(
    r"\b(январ[ьяе]?|феврал[ьяе]?|март[ае]?|апрел[ьяе]?|ма[еяй]|июн[ьяе]?|июл[ьяе]?|август[ае]?|сентябр[ьяе]?|октябр[ьяе]?|ноябр[ьяе]?|декабр[ьяе]?)\b",
    re.IGNORECASE | re.UNICODE,
)
_MONTH_NUM_RE = re.compile(r"(?:^|\D)(0[1-9]|1[0-2])[./](20\d\d)(?:\D|$)", re.UNICODE)


def extract_month_from_text(s: Optional[str]) -> Optional[int]:
    """Извлекает номер месяца (1..12) из текста по русскому названию или формату MM.YYYY."""
    if not s:
        return None
    text = str(s).lower()
    m_word = _MONTH_WORD_RE.search(text)
    if m_word:
        word = m_word.group(1).lower()
        for stem, num in RU_MONTHS_MAP.items():
            if re.search(f"^{stem}", word):
                return num
    m_num = _MONTH_NUM_RE.search(text)
    if m_num:
        try:
            return int(m_num.group(1))
        except (ValueError, TypeError):
            pass
    return None


class DuckPayment:
    """Duck-typed объект для extract_basis и basis_key."""
    def __init__(self, purpose_text: Optional[str]):
        self.purpose_text = purpose_text or ""
        self.parsed_documents = extract_all_documents(self.purpose_text) if self.purpose_text else {}


def _get_row_amount(r: dict) -> Decimal:
    paid = r.get("paid")
    if paid is not None:
        try:
            return Decimal(str(paid))
        except Exception:
            pass
    fact = r.get("fact") or {}
    if isinstance(fact, dict) and fact.get("amount") is not None:
        try:
            return Decimal(str(fact["amount"]))
        except Exception:
            pass
    return Decimal(0)


async def audit_sheet_payments(
    db: AsyncSession,
    subsidy_id: int,
    rows: list[dict],
    groups: list[dict],
) -> dict:
    """Аудит платёжных колонок таблицы: дубли ВПР-клонов, конфликт месяцев, сверка с BankPayment."""
    checked_count = 0
    suspect_count = 0
    issues: list[dict] = []

    # 1. Загружаем доступные BankPayment субсидии
    subsidy = await db.get(Subsidy, subsidy_id)
    free_bps: list[BankPayment] = []
    if subsidy:
        stmt = (
            select(BankPayment)
            .where(subsidy_scope_clause(subsidy))
            .order_by(BankPayment.payment_date.asc(), BankPayment.id.asc())
        )
        all_bps = (await db.execute(stmt)).scalars().all()
        executed_bps = [bp for bp in all_bps if (bp.status or "").upper().strip() in EXECUTED_STATUSES]

        # Занятые bank_payment_id
        attached_stmt = select(Payment.bank_payment_id).join(Purchase, Purchase.id == Payment.purchase_id).where(
            Purchase.subsidy_id == subsidy_id,
            Payment.confirmed_by_statement.is_(True),
            Payment.bank_payment_id.isnot(None),
        )
        attached_ids = set((await db.execute(attached_stmt)).scalars().all())
        free_bps = [bp for bp in executed_bps if bp.id not in attached_ids]

    used_suggested_bp_ids: set[int] = set()

    # 2. Анализ строк с платежными реквизитами
    rows_with_pay = []
    for r in rows:
        if r.get("skip_reason") == "category_empty":
            continue
        paid_val = r.get("paid")
        has_positive_paid = False
        if paid_val is not None:
            try:
                has_positive_paid = Decimal(str(paid_val)) > 0
            except Exception:
                pass
        has_pay = bool(
            r.get("payment_doc_number")
            or r.get("payment_purpose")
            or has_positive_paid
        )
        if has_pay:
            rows_with_pay.append(r)

    checked_count = len(rows_with_pay)

    # Индексация для поиска дублей внутри листа
    # Ключи: doc_key = (norm_doc, doc_date), basis_key_val
    by_doc: dict[tuple, list[dict]] = {}
    by_basis: dict[str, list[dict]] = {}

    for r in rows_with_pay:
        doc_no = normalize_doc_number(str(r.get("payment_doc_number") or ""))
        doc_date = str(r.get("payment_doc_date") or "")
        if doc_no:
            by_doc.setdefault((doc_no, doc_date), []).append(r)

        purpose = r.get("payment_purpose") or ""
        duck = DuckPayment(purpose)
        b = extract_basis(duck)
        bk = basis_key(duck)
        if b.kind and b.number:
            by_basis.setdefault(f"{b.kind}:{normalize_doc_number(b.number)}", []).append(r)
        elif bk:
            by_basis.setdefault(bk, []).append(r)

    # Вспомогательная функция определения лучшей строки из дубликатов
    def pick_best_row(dup_rows: list[dict]) -> dict:
        for r in dup_rows:
            r_month = extract_month_from_text(f"{r.get('name', '')} {r.get('subject', '')} {r.get('order_no', '')}")
            p_month = extract_month_from_text(r.get("payment_purpose"))
            duck = DuckPayment(r.get("payment_purpose"))
            b = extract_basis(duck)
            if b.date and not p_month:
                p_month = b.date.month
            if r_month and p_month and r_month == p_month:
                return r
        return dup_rows[0]

    # Маркируем дубли внутри листа
    duplicate_groups = list(by_doc.values()) + list(by_basis.values())
    seen_dup_pairs: set[tuple[int, int]] = set()

    for dup_list in duplicate_groups:
        # Уникальные строки в группе дублей
        uniq_rows = {r["row"]: r for r in dup_list}.values()
        if len(uniq_rows) < 2:
            continue
        best_r = pick_best_row(list(uniq_rows))
        for r in uniq_rows:
            if r["row"] == best_r["row"]:
                continue
            pair_key = (min(r["row"], best_r["row"]), max(r["row"], best_r["row"]))
            if pair_key in seen_dup_pairs:
                continue
            seen_dup_pairs.add(pair_key)

            r["payment_doc_suspect"] = True
            doc_no = r.get("payment_doc_number") or "?"
            doc_date = str(r.get("payment_doc_date") or "")
            duck = DuckPayment(r.get("payment_purpose"))
            basis_info = extract_basis(duck)
            basis_label = basis_info.label or r.get("payment_purpose") or "б/н"

            msg = (
                f"Подозрение на дублирование реквизитов платежа (ВПР-клон): п/п №{doc_no} от {doc_date} "
                f"(основание: {basis_label}) дублирует строку {best_r['row']}."
            )
            r.setdefault("warnings", []).append(msg)

            issues.append({
                "row": r["row"],
                "group_key": r.get("group_key"),
                "kind": "sheet_payment_duplicate",
                "message": msg,
                "sheet_doc_number": r.get("payment_doc_number"),
                "sheet_doc_date": str(r.get("payment_doc_date")) if r.get("payment_doc_date") else None,
                "sheet_purpose": r.get("payment_purpose"),
                "sheet_basis": basis_label,
                "suggested_bank_payment": None,
            })

    # Проверка конфликта месяцев
    for r in rows_with_pay:
        r_month = extract_month_from_text(f"{r.get('name', '')} {r.get('subject', '')} {r.get('order_no', '')}")
        p_month = extract_month_from_text(r.get("payment_purpose"))
        duck = DuckPayment(r.get("payment_purpose"))
        b = extract_basis(duck)
        if b.date and not p_month:
            p_month = b.date.month

        if r_month and p_month and r_month != p_month:
            r["payment_doc_suspect"] = True
            r_m_name = RU_MONTH_NAMES.get(r_month, str(r_month))
            p_m_name = RU_MONTH_NAMES.get(p_month, str(p_month))
            basis_label = b.label or r.get("payment_purpose") or "б/н"
            msg = (
                f"Несоответствие месяца/периода: в позиции указан {r_m_name}, а в назначении платежа "
                f"из таблицы — {p_m_name} (основание: {basis_label})."
            )
            if msg not in (r.get("warnings") or []):
                r.setdefault("warnings", []).append(msg)
                issues.append({
                    "row": r["row"],
                    "group_key": r.get("group_key"),
                    "kind": "sheet_payment_period_mismatch",
                    "message": msg,
                    "sheet_doc_number": r.get("payment_doc_number"),
                    "sheet_doc_date": str(r.get("payment_doc_date")) if r.get("payment_doc_date") else None,
                    "sheet_purpose": r.get("payment_purpose"),
                    "sheet_basis": basis_label,
                    "suggested_bank_payment": None,
                })

    # Сверка с выпиской и подбор свободных кандидатов BankPayment
    for issue in issues:
        r = next((row for row in rows_with_pay if row["row"] == issue["row"]), None)
        if not r:
            continue

        existing_suggestion = next(
            (i["suggested_bank_payment"] for i in issues if i["row"] == issue["row"] and i.get("suggested_bank_payment")),
            None,
        )
        if existing_suggestion:
            issue["suggested_bank_payment"] = existing_suggestion
            continue

        row_amt = _get_row_amount(r)
        r_inn = str(r.get("inn") or "").strip()
        r_supplier = str(r.get("supplier") or "").strip().lower()
        r_month = extract_month_from_text(f"{r.get('name', '')} {r.get('subject', '')}")

        # Поиск среди свободных кандидатов
        candidates: list[tuple[int, BankPayment]] = []
        for bp in free_bps:
            if bp.id in used_suggested_bp_ids:
                continue
            bp_amt = Decimal(str(bp.amount)) if bp.amount is not None else Decimal(0)
            if abs(bp_amt - row_amt) > Decimal("0.02"):
                continue

            # Проверка контрагента
            bp_inn = str(bp.payee_inn or "").strip()
            bp_payee = str(bp.payee_name or "").strip().lower()
            inn_match = bool(r_inn and bp_inn and r_inn == bp_inn)
            name_match = bool(r_supplier and bp_payee and (r_supplier in bp_payee or bp_payee in r_supplier))
            if not (inn_match or name_match):
                continue

            # Должно отличаться назначение или основание от ошибочного табличного
            bp_basis = extract_basis(bp)
            bp_month = extract_month_from_text(bp.purpose_text) or (bp_basis.date.month if bp_basis.date else None)
            score = 0
            if r_month and bp_month and r_month == bp_month:
                score += 10
            if bp.payment_number != r.get("payment_doc_number"):
                score += 2
            candidates.append((score, bp))

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            chosen_bp = candidates[0][1]
            used_suggested_bp_ids.add(chosen_bp.id)
            bp_basis = extract_basis(chosen_bp)
            issue["suggested_bank_payment"] = {
                "id": chosen_bp.id,
                "payment_number": chosen_bp.payment_number,
                "payment_date": chosen_bp.payment_date.isoformat() if chosen_bp.payment_date else None,
                "amount": float(chosen_bp.amount or 0),
                "purpose_text": chosen_bp.purpose_text,
                "basis_label": bp_basis.label or chosen_bp.purpose_text,
            }

    # Отмечаем группы с подозрительными строками
    suspect_rows = {r["row"] for r in rows if r.get("payment_doc_suspect")}
    suspect_count = len(suspect_rows)
    for g in groups:
        if any(rn in suspect_rows for rn in g.get("rows", [])):
            g["payment_doc_suspect"] = True

    verified_count = max(0, checked_count - suspect_count)
    return {
        "checked_count": checked_count,
        "verified_count": verified_count,
        "suspect_count": suspect_count,
        "issues": issues,
    }
