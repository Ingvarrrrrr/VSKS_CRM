"""Единый сборщик контрагентов (поставщиков) для авансовых отчётов и служебных записок.

ПРАВИЛО №6 (SSOT): один источник логики сбора и дедупликации контрагентов из
позиций закупки (`p.items`), фискальных чеков (`PurchaseReceipt`) и головного
контрагента закупки (`p.contractor`).
"""
from __future__ import annotations

import re
from typing import Iterable, Optional


def _clean_inn(raw) -> str:
    return re.sub(r"\D", "", str(raw or ""))


def _norm_name(raw) -> str:
    return " ".join(str(raw or "").strip().lower().split())


def collect_advance_contractors(
    p,
    receipts: Optional[Iterable] = None,
    fallback_contractor=None,
) -> list[str]:
    """Собрать уникальных контрагентов закупки в порядке появления:
      1) из `p.items` (`item.contractor.name` / `item.contractor_name`,
         дедуп по очищенному ИНН `contractor_inn` или нормализованному имени);
      2) из `receipts` (`seller_name` / `seller_inn`, если ещё не добавлен);
      3) если список пуст — fallback на `p.contractor.name` (если задан).
    """
    names: list[str] = []
    seen_inns: set[str] = set()
    seen_names: set[str] = set()

    def _add(raw_name, raw_inn=None) -> None:
        name = str(raw_name or "").strip()
        if not name:
            return
        inn = _clean_inn(raw_inn)
        norm = _norm_name(name)
        if inn and inn in seen_inns:
            return
        if norm in seen_names:
            return
        if inn:
            seen_inns.add(inn)
        seen_names.add(norm)
        names.append(name)

    for item in (getattr(p, "items", None) or []):
        ctr = getattr(item, "contractor", None)
        item_name = (getattr(ctr, "name", None) if ctr is not None else None) or getattr(item, "contractor_name", None)
        item_inn = (getattr(ctr, "inn", None) if ctr is not None else None) or getattr(item, "contractor_inn", None)
        _add(item_name, item_inn)

    for rcpt in (receipts or []):
        _add(getattr(rcpt, "seller_name", None), getattr(rcpt, "seller_inn", None))

    if not names:
        ctr = fallback_contractor if fallback_contractor is not None else getattr(p, "contractor", None)
        if ctr is not None:
            _add(getattr(ctr, "name", None), getattr(ctr, "inn", None))

    return names


def apply_advance_contractors_context(
    context: dict,
    p,
    receipts: Optional[Iterable] = None,
    fallback_contractor=None,
) -> list[str]:
    """Проставить `contractors_list` и `contractors_count` в `context`.

    Для авансовых отчётов (`p.purchase_method == 'advance'`) при наличии > 1
    контрагента также подставляет `contractors_list` в `contractor_name`,
    `contractor_short_name` и `contractor_full_name`, чтобы существующие
    шаблоны служебных записок с `{{contractor_name}}` выводили всех
    поставщиков через запятую. При 0 или 1 контрагенте существующие поля
    контрагента не изменяются.
    """
    names = collect_advance_contractors(p, receipts=receipts, fallback_contractor=fallback_contractor)
    contractors_list = ", ".join(names)
    context["contractors_list"] = contractors_list
    context["contractors_count"] = len(names)

    if getattr(p, "purchase_method", None) == "advance" and len(names) > 1:
        context["contractor_name"] = contractors_list
        context["contractor_short_name"] = contractors_list
        context["contractor_full_name"] = contractors_list

    return names
