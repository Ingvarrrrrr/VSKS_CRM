"""SSOT расчёта фактической суммы к возмещению по авансовому отчёту для СЗ.

При загрузке чеков в `p.acceptance_docs` сохраняется полная `receipt.total_sum`,
которая не обновляется, если пользователь удалил часть позиций из `p.items`.
Для авансового отчёта (`purchase_method == "advance"`) сумма в СЗ берётся по
фактическим оставшимся позициям `p.items` (с фильтрацией по выбранным чекам при
переданном `doc_indices_csv`).
"""
from __future__ import annotations

from typing import Optional


def item_amount(it) -> float:
    """Сумма позиции: `total_price`, либо фолбэк `quantity * unit_price`."""
    total = getattr(it, "total_price", None)
    if total is not None:
        try:
            return float(total)
        except (TypeError, ValueError):
            return 0.0
    qty = getattr(it, "quantity", None)
    price = getattr(it, "unit_price", None)
    if qty is not None and price is not None:
        try:
            return float(qty) * float(price)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def sum_advance_items(items) -> float:
    """Сумма всех позиций авансового отчёта."""
    return sum(item_amount(it) for it in (items or []))


def _get_loaded_items(p):
    """Возвращает `p.items`, не вызывая lazy-load на незагруженной ORM-модели."""
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy.exc import NoInspectionAvailable
    from sqlalchemy.orm.state import InstanceState

    try:
        state = sa_inspect(p)
    except NoInspectionAvailable:
        return getattr(p, "items", None)
    if isinstance(state, InstanceState) and "items" in state.unloaded:
        return None
    return getattr(p, "items", None)


def resolve_advance_items_total(p) -> Optional[float]:
    """Фактическая сумма оставшихся `p.items` для авансового отчёта (None если не-аванс или пусто)."""
    if getattr(p, "purchase_method", None) != "advance":
        return None
    items = list(_get_loaded_items(p) or [])
    if not items:
        return None
    return sum_advance_items(items)


def _norm_receipt_id(val):
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return str(val)


def _is_subset_selected(raw_docs: list, selected: list, doc_indices_csv: Optional[str]) -> bool:
    if not doc_indices_csv:
        return False
    indices = {int(i.strip()) for i in doc_indices_csv.split(",") if i.strip().isdigit()}
    valid = {i for i in indices if 0 <= i < len(raw_docs)}
    return bool(selected) and valid != set(range(len(raw_docs)))


def resolve_advance_acceptance_amount(
    p,
    raw_docs: list,
    selected: list,
    doc_indices_csv: Optional[str],
) -> Optional[float]:
    """Фактическая сумма к возмещению по `p.items` для авансового отчёта.

    Возвращает `None` для не-авансовых закупок или при пустом `p.items` —
    в этом случае `_build_acceptance_doc_context` сохраняет прежнюю логику.
    """
    if getattr(p, "purchase_method", None) != "advance":
        return None

    items = list(_get_loaded_items(p) or [])
    if not items:
        return None

    if not _is_subset_selected(raw_docs, selected, doc_indices_csv):
        return sum_advance_items(items)

    if all(getattr(it, "receipt_id", None) is None for it in items):
        return sum_advance_items(items)

    selected_receipt_ids = {
        rid
        for d in selected
        if isinstance(d, dict)
        for rid in (_norm_receipt_id(d.get("receipt_id")),)
        if rid is not None
    }
    items_total = sum(
        item_amount(it)
        for it in items
        if _norm_receipt_id(getattr(it, "receipt_id", None)) in selected_receipt_ids
    )
    manual_total = sum(
        float(d.get("amount") or 0)
        for d in selected
        if isinstance(d, dict) and _norm_receipt_id(d.get("receipt_id")) is None
    )
    return items_total + manual_total
