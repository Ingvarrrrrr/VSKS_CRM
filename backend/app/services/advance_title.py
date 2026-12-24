# -*- coding: utf-8 -*-
"""Единый SSOT-хелпер (ПРАВИЛО №6) формирования названия авансового отчёта
и безопасных фрагментов имени файла.

Строгий порядок компонентов (требование владельца, CL-54):
  1) Субсидия -> 2) Имя (кому возмещается) -> 3) Сумма -> 4) Предмет авансового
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
) -> str:
    """Собирает название авансового отчёта в строгом порядке:
    Субсидия — Имя — Сумма — Предмет. Пустые части пропускаются.
    """
    parts = [
        _clean_text_part(subsidy_name),
        _clean_text_part(recipient_name),
        format_advance_amount(amount),
        _clean_text_part(subject),
    ]
    return " — ".join(p for p in parts if p)


def format_advance_filename_part(
    subsidy_name: Optional[str],
    recipient_name: Optional[str],
    amount: Decimal | float | int | str | None,
    subject: Optional[str],
    *,
    max_len: int = 100,
) -> str:
    """Безопасная обрезанная строка для имени файла документа авансового отчёта."""
    title = format_advance_title(subsidy_name, recipient_name, amount, subject)
    if not title:
        return ""
    cleaned = title.replace("/", "-")
    cleaned = re.sub(r"[\x00-\x1f]+", "", cleaned)
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned.strip())
    return cleaned[:max_len].strip("._-")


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
        val = getattr(purchase, attr, None)
        if val is not None:
            try:
                if Decimal(str(val)) > 0:
                    return val
            except (InvalidOperation, ValueError, TypeError):
                continue

    try:
        from app.services.purchase_amounts import purchase_amounts
        eff = purchase_amounts(purchase).effective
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
    title = format_advance_title(
        subsidy_name,
        recipient_name,
        resolved_amount,
        getattr(purchase, "subject", None),
    )
    if not title:
        reg = getattr(purchase, "registry_number", None)
        pid = getattr(purchase, "id", "")
        title = f"Возмещение по авансовому отчёту {reg or f'#{pid}'}"
    return title[:499]
