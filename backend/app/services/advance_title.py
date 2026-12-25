# -*- coding: utf-8 -*-
"""Единый SSOT-хелпер (ПРАВИЛО №6) формирования названия авансового отчёта
и безопасных фрагментов имени файла.

Строгий порядок компонентов (требование владельца, CL-54):
  1) Субсидия -> 2) Имя (кому возмещается) -> 3) Сумма -> 4) Предмет авансового -> 5) Короткий номер (№...)
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def _clean_text_part(value: Optional[str]) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def extract_short_advance_number(
    value: str | int | None = None,
    *fallbacks: str | int | None,
) -> str:
    """Извлекает короткий номер авансового отчёта в формате `№<последняя группа цифр>`.

    Примеры:
      - `2026-ФАДМ-04970` -> `№04970`
      - `АВ-1861` -> `№1861`
      - `№04970` / `04970` -> `№04970` (без дублирования `№№`)
      - `б/н` / `№б/н` -> `№б/н`
    """
    for candidate in (value, *fallbacks):
        if candidate is None or isinstance(candidate, bool):
            continue
        raw = _clean_text_part(str(candidate))
        if not raw:
            continue
        digit_groups = re.findall(r"\d+", raw)
        if digit_groups:
            return f"№{digit_groups[-1]}"
        stripped = raw.lstrip("№").strip()
        if stripped:
            return f"№{stripped}"
    return ""


def _sanitize_filename_segment(text: str) -> str:
    cleaned = text.replace("/", "-")
    cleaned = re.sub(r"[\x00-\x1f]+", "", cleaned)
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned.strip())
    return cleaned.strip("._-")


def format_advance_amount(amount: Decimal | float | int | str | None) -> str:
    """Форматирует сумму в рублях (`12 559,00 ₽`). При None / <= 0 возвращает ''."""
    if amount is None or isinstance(amount, bool):
        return ""
    try:
        dec = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except (InvalidOperation, ValueError, TypeError):
        return ""
    if dec <= 0:
        return ""
    return f"{dec:,.2f}".replace(",", " ").replace(".", ",") + " ₽"


def format_advance_title(
    subsidy_name: Optional[str],
    recipient_name: Optional[str],
    amount: Decimal | float | int | str | None,
    subject: Optional[str],
    number: str | int | None = None,
) -> str:
    """Собирает название авансового отчёта в строгом порядке:
    Субсидия — Имя — Сумма — Предмет — №Номер. Пустые части пропускаются.
    """
    parts = [
        _clean_text_part(subsidy_name),
        _clean_text_part(recipient_name),
        format_advance_amount(amount),
        _clean_text_part(subject),
        extract_short_advance_number(number),
    ]
    return " — ".join(p for p in parts if p)


def format_advance_filename_part(
    subsidy_name: Optional[str],
    recipient_name: Optional[str],
    amount: Decimal | float | int | str | None,
    subject: Optional[str],
    number: str | int | None = None,
    *,
    max_len: int = 100,
) -> str:
    """Безопасная обрезанная строка для имени файла документа авансового отчёта.

    Гарантирует, что при обрезке длинного предмета короткий номер (`№04970`)
    никогда не обрезается и всегда сохраняется в конце строки.
    """
    head_title = format_advance_title(subsidy_name, recipient_name, amount, subject)
    short_num = _sanitize_filename_segment(extract_short_advance_number(number))
    if not head_title and not short_num:
        return ""
    if not short_num:
        return _sanitize_filename_segment(head_title)[:max_len].strip("._-")
    if not head_title:
        return short_num

    head_clean = _sanitize_filename_segment(head_title)
    sep = "_—_"
    full = f"{head_clean}{sep}{short_num}"
    if len(full) <= max_len:
        return full

    budget_for_head = max_len - len(sep) - len(short_num)
    if budget_for_head <= 0:
        return short_num
    trimmed_head = head_clean[:budget_for_head].strip("._-—")
    return f"{trimmed_head}{sep}{short_num}" if trimmed_head else short_num


_PURCHASE_AMOUNTS_ATTRS = (
    "planned_total_price",
    "contract_price",
    "acceptance_docs",
    "acceptance_doc_amount",
    "payment_amount",
    "purchase_contract_type",
    "parent_purchase_id",
    "status",
    "payment_amount_declared",
)


def _safe_loaded_attr(obj: Any, attr: str) -> Any:
    """Читает атрибут без триггера lazy-load на незагруженном/expired ORM-объекте."""
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.exc import NoInspectionAvailable
    from sqlalchemy.orm.state import InstanceState

    try:
        state = sa_inspect(obj)
    except NoInspectionAvailable:
        return getattr(obj, attr, None)
    if isinstance(state, InstanceState) and attr in state.unloaded:
        return None
    return getattr(obj, attr, None)


def _purchase_snapshot_for_amounts(purchase: Any) -> Any:
    """Готовит безопасный объект для `purchase_amounts`, если среди колонок ORM есть unloaded."""
    from types import SimpleNamespace
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.exc import NoInspectionAvailable
    from sqlalchemy.orm.state import InstanceState

    try:
        state = sa_inspect(purchase)
    except NoInspectionAvailable:
        return purchase
    if not isinstance(state, InstanceState):
        return purchase
    if not any(attr in state.unloaded for attr in _PURCHASE_AMOUNTS_ATTRS):
        return purchase
    return SimpleNamespace(**{attr: _safe_loaded_attr(purchase, attr) for attr in _PURCHASE_AMOUNTS_ATTRS})


def resolve_purchase_advance_amount(
    purchase: Any,
    *,
    items_sum: Decimal | float | int | None = None,
) -> Decimal | float | int | None:
    """Возвращает сумму авансового отчёта с объекта Purchase без запросов к БД."""
    if items_sum is not None:
        return items_sum

    from app.services.documents.advance_amount import resolve_advance_items_total

    items_total = resolve_advance_items_total(purchase)
    if items_total is not None and items_total > 0:
        return items_total

    for attr in ("total_nmck", "planned_total_price", "contract_price", "nmck"):
        val = _safe_loaded_attr(purchase, attr)
        if val is not None:
            try:
                if Decimal(str(val)) > 0:
                    return val
            except (InvalidOperation, ValueError, TypeError):
                continue

    try:
        from app.services.purchase_amounts import purchase_amounts
        eff = purchase_amounts(_purchase_snapshot_for_amounts(purchase)).effective
        if eff is not None and eff > 0:
            return eff
    except Exception:
        pass
    return None


async def build_advance_wish_title(
    db: AsyncSession,
    purchase: Any,
    *,
    amount: Decimal | float | int | None = None,
    subsidy_name: Optional[str] = None,
    recipient_name: Optional[str] = None,
    number: str | int | None = None,
) -> str:
    """Собирает `title` для заявки-компаньона авансового отчёта из БД/Purchase.

    Fallback на `Возмещение по авансовому отчёту ...`, если все 4 части пустые.
    """
    if subsidy_name is None:
        loaded_sub = purchase.__dict__.get("subsidy") if hasattr(purchase, "__dict__") else None
        subsidy_name = getattr(loaded_sub, "name", None) if loaded_sub is not None else getattr(purchase, "subsidy_name", None)
        if subsidy_name is None and getattr(purchase, "subsidy_id", None):
            from app.models.subsidy import Subsidy
            res = await db.execute(select(Subsidy.name).where(Subsidy.id == purchase.subsidy_id))
            if res is not None:
                subsidy_name = res.scalar_one_or_none()

    if recipient_name is None:
        loaded_ru = purchase.__dict__.get("reimbursement_user") if hasattr(purchase, "__dict__") else None
        if loaded_ru is not None:
            recipient_name = getattr(loaded_ru, "full_name", None) or getattr(loaded_ru, "username", None)
        else:
            recipient_name = getattr(purchase, "reimbursement_user_name", None)
        if recipient_name is None and getattr(purchase, "reimbursement_user_id", None):
            from app.models.user import User
            res = await db.execute(
                select(User.full_name, User.username).where(User.id == purchase.reimbursement_user_id)
            )
            if res is not None:
                row = res.one_or_none() if hasattr(res, "one_or_none") else None
                if row:
                    recipient_name = row[0] or row[1]

    resolved_amount = resolve_purchase_advance_amount(purchase, items_sum=amount)
    subj = getattr(purchase, "subject", None)
    has_content = any([
        _clean_text_part(subsidy_name),
        _clean_text_part(recipient_name),
        format_advance_amount(resolved_amount),
        _clean_text_part(subj),
    ])
    if has_content:
        resolved_number = (
            number
            if number is not None
            else (
                getattr(purchase, "registry_number", None)
                or getattr(purchase, "purchase_number", None)
                or getattr(purchase, "id", None)
            )
        )
        title = format_advance_title(
            subsidy_name,
            recipient_name,
            resolved_amount,
            subj,
            number=resolved_number,
        )
    else:
        reg = getattr(purchase, "registry_number", None)
        pid = getattr(purchase, "id", "")
        title = f"Возмещение по авансовому отчёту {reg or f'#{pid}'}"
    return title[:499]
