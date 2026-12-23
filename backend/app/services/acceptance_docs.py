"""ПРАВИЛО №6 (2026-09-07, группа D4) — единственный писатель/читатель
Purchase.acceptance_docs (JSONB) + вычисляемых legacy-скаляров
acceptance_doc_name/date/number/amount.

Контекст (инвентаризация): закрывающие документы закупки хранились ДВАЖДЫ —
в JSONB-массиве `acceptance_docs` (`[{name, number, date, amount, receipt_id,
file_id, type?, source?}, ...]`) и в 4 скалярных колонках Purchase
(`acceptance_doc_name/date/number/amount`), которые исторически держали ровно
ОДИН документ. Три места писали в оба хранилища параллельно
(`routers/purchase_receipts.py`, `routers/purchases.py` PUT/PATCH,
`services/purchase_import_parser.py`), рискуя разойтись; чтения были
разбросаны по ~15 файлам, часть — напрямую по скалярам без фолбэка на JSONB.

РЕШЕНИЕ: источник истины — JSONB `acceptance_docs`. Скаляры
acceptance_doc_name/date/number/amount — ПРОИЗВОДНЫЙ КЭШ (правка координатора,
2026-09-07): report-builder (field_registry.py/pivot_engine.py) читает их как
сырые SQL-колонки и не может звать Python derived_scalars() (JSONB-выражение
там ломает _build_filters()/_extract_value(), см. field_registry.py) — поэтому
колонки ОСТАЮТСЯ, но пишет их ТОЛЬКО этот модуль, одним триггером —
sync_scalars(p), вызываемым в конце add_doc/remove_doc/replace_docs. Прямая
запись в эти 4 колонки где-либо ещё запрещена (см. комментарий у
Purchase.acceptance_doc_* в app/models/purchase.py).

Все читатели, кроме report-builder'а, обязаны использовать derived_scalars()/
total_amount() НАПРЯМУЮ (единый читатель, вычисляется из JSONB на лету), а НЕ
кэш-колонки — так сериализатор (PurchaseOut) остаётся верным даже если кэш
почему-то разошёлся.

Публичное API:
  dedup(docs)                — убрать дубли по ключу (type, number, amount)
                                (та же семантика, что backfill Phase 26-ooo).
  add_doc(p, doc)             — добавить документ (append + dedup + flag_modified
                                 + sync_scalars).
  remove_doc(p, predicate)    — удалить документы, для которых predicate(doc)
                                 True (+ sync_scalars, если что-то удалено).
  replace_docs(p, docs)       — заменить весь список (dedup + flag_modified +
                                 sync_scalars).
  sum_docs_amount(docs)       — Σ amount по списку документов (без обращения к Purchase).
  derived_scalars(p)          — {name, number, date} ПЕРВОГО документа
                                 (docs[0]) + amount = Σ amount по ВСЕМ
                                 документам (sum_docs_amount), с фолбэком на
                                 текущие значения скаляров, если acceptance_docs пуст.
  sync_scalars(p)             — пишет derived_scalars(p) в 4 колонки-кэш
                                 (единственное разрешённое место записи).
  total_amount(p)             — Σ amount по ВСЕМ документам с фолбэком на
                                 legacy acceptance_doc_amount, если пуст.
"""
from __future__ import annotations

from datetime import date as _date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Optional

from sqlalchemy.orm.attributes import flag_modified


def _dec(v: Any) -> Optional[Decimal]:
    """None остаётся None; всё прочее (Decimal/float/int/str-число) → Decimal."""
    if v is None or v == "":
        return None
    try:
        return v if isinstance(v, Decimal) else Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


_DEDUP_MERGE_FIELDS = ("receipt_id", "file_id", "type", "source", "name", "date")


def _doc_kind(d: dict) -> str:
    """Нормализованный вид документа: type (от чеков) или name (из UI/легаси)."""
    return str(d.get("type") or d.get("name") or "").strip().lower()


def _doc_key(d: dict) -> tuple:
    """Ключ дедупа — (normalized_kind, number, round(amount, 2)).
    Нормализует вид через (type or name).strip().lower(), чтобы записи
    {'name': 'Чек', ...} (после UI) и {'type': 'Чек', ...} (после recompute)
    всегда давали один ключ."""
    return (
        _doc_kind(d),
        str(d.get("number") or "").strip(),
        round(float(d.get("amount") or 0), 2),
    )


def _merge_doc_fields(target: dict, source: dict) -> None:
    """Переносит недостающие служебные поля с дубля на оставленную запись."""
    for field in _DEDUP_MERGE_FIELDS:
        if not target.get(field) and source.get(field):
            target[field] = source.get(field)


def find_receipt_doc(docs: list, receipt_id: Any, fd_num: Any, amount: Any) -> Optional[dict]:
    """Найти в acceptance_docs запись, соответствующую чеку:
    сначала по exact receipt_id, затем fallback для legacy/UI-записи без
    receipt_id по виду 'Чек' (type или name), номеру ФД и сумме."""
    for d in docs or []:
        if isinstance(d, dict) and d.get("receipt_id") == receipt_id:
            return d
    fd_str = str(fd_num or "").strip()
    if not fd_str:
        return None
    amt_val = float(amount or 0)
    for d in docs or []:
        if not isinstance(d, dict) or d.get("receipt_id"):
            continue
        if _doc_kind(d) == "чек" and str(d.get("number") or "").strip() == fd_str:
            try:
                if abs(float(d.get("amount") or 0) - amt_val) < 0.01:
                    return d
            except (TypeError, ValueError):
                return d
    return None


def dedup(docs: list) -> list:
    """Убрать дубли по receipt_id (даже при пустом number) и по (kind, number,
    amount) при непустом number. При схлопывании дубля переносит недостающие
    служебные поля (receipt_id, file_id, type, source, name, date) на kept."""
    seen_keys: dict[tuple, dict] = {}
    seen_receipt_ids: dict[Any, dict] = {}
    kept: list = []
    for d in docs:
        if not isinstance(d, dict):
            kept.append(d)
            continue
        key = _doc_key(d)
        rid = d.get("receipt_id")
        has_rid = rid is not None and rid != ""

        target: Optional[dict] = None
        if has_rid and rid in seen_receipt_ids:
            target = seen_receipt_ids[rid]
        elif key[1] != "" and key in seen_keys:
            candidate = seen_keys[key]
            c_rid = candidate.get("receipt_id")
            if not (has_rid and c_rid is not None and c_rid != "" and c_rid != rid):
                target = candidate

        if target is not None:
            _merge_doc_fields(target, d)
            merged_rid = target.get("receipt_id")
            if merged_rid is not None and merged_rid != "":
                seen_receipt_ids.setdefault(merged_rid, target)
            continue

        entry = dict(d)
        if key[1] != "":
            seen_keys.setdefault(key, entry)
        if has_rid:
            seen_receipt_ids[rid] = entry
        kept.append(entry)
    return kept


def _clear_scalars(p) -> None:
    p.acceptance_doc_name = None
    p.acceptance_doc_number = None
    p.acceptance_doc_date = None
    p.acceptance_doc_amount = None


def replace_docs(p, docs: list) -> None:
    """Заменить весь acceptance_docs целиком — с дедупом + flag_modified +
    sync_scalars. Единственный способ ЗАПИСАТЬ acceptance_docs, которым
    обязаны пользоваться все писатели (PUT/PATCH закупки, импорт,
    авто-добавление чека)."""
    had_docs = bool(getattr(p, "acceptance_docs", None))
    p.acceptance_docs = dedup(list(docs or []))
    flag_modified(p, "acceptance_docs")
    if not p.acceptance_docs and had_docs:
        _clear_scalars(p)
    else:
        sync_scalars(p)


def add_doc(p, doc: dict) -> bool:
    """Добавить один документ к существующему списку (append + dedup +
    flag_modified + sync_scalars). Возвращает True, если документ реально
    добавлен (не был дублем уже существующей записи по ключу (type, number,
    amount)) — вызывающий код, которому нужна более тонкая проверка «этот же
    чек/receipt_id уже записан», обязан проверить это САМ до вызова
    (см. purchase_receipts.py)."""
    original = list(getattr(p, "acceptance_docs", None) or [])
    deduped = dedup(original + [doc])
    p.acceptance_docs = deduped
    flag_modified(p, "acceptance_docs")
    sync_scalars(p)
    return len(deduped) > len(original)


def remove_doc(p, predicate: Callable[[dict], bool]) -> list:
    """Удалить документы, для которых predicate(doc) истинен (+ sync_scalars,
    если что-то реально удалено). Возвращает список УДАЛЁННЫХ документов
    (пустой, если ничего не удалено — в этом случае acceptance_docs НЕ
    трогается, flag_modified/sync_scalars не вызываются)."""
    existing = list(getattr(p, "acceptance_docs", None) or [])
    kept = [d for d in existing if not (isinstance(d, dict) and predicate(d))]
    removed = [d for d in existing if isinstance(d, dict) and predicate(d)]
    if removed:
        p.acceptance_docs = kept
        flag_modified(p, "acceptance_docs")
        if not kept:
            _clear_scalars(p)
        else:
            sync_scalars(p)
    return removed


def sum_docs_amount(docs: list) -> Optional[Decimal]:
    """Σ amount по списку документов. None, если список пуст ИЛИ ни у одного
    документа нет amount (чтобы вызывающий код мог отличить «нет данных» от
    легитимного нуля)."""
    total: Optional[Decimal] = None
    for d in docs or []:
        if not isinstance(d, dict):
            continue
        amt = _dec(d.get("amount"))
        if amt is None:
            continue
        total = amt if total is None else total + amt
    return total


def _parse_doc_date(raw: Any) -> Optional[_date]:
    """acceptance_docs хранит дату как ISO-строку ('YYYY-MM-DD'); legacy-
    колонка — как date. Нормализуем к date для единообразия у читателей,
    которые форматируют её как обычную дату Purchase."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, _date):
        return raw
    if isinstance(raw, str):
        try:
            return _date.fromisoformat(raw[:10])
        except ValueError:
            return None
    return None


def derived_scalars(p) -> dict:
    """{name, number, date, amount} — name/number/date ПЕРВОГО документа
    (docs[0]), а amount = sum_docs_amount(docs) (Σ по ВСЕМ закрывающим
    документам, чтобы при мульти-чеках/мульти-актах скалярный кэш и API
    отдавали полную сумму, а не сумму одного первого чека); с фолбэком
    на legacy-скаляры, если acceptance_docs пуст.
    """
    docs = list(getattr(p, "acceptance_docs", None) or [])
    if docs and isinstance(docs[0], dict):
        first = docs[0]
        return {
            "name": first.get("name") or None,
            "number": first.get("number") or None,
            "date": _parse_doc_date(first.get("date")),
            "amount": sum_docs_amount(docs),
        }
    return {
        "name": getattr(p, "acceptance_doc_name", None),
        "number": getattr(p, "acceptance_doc_number", None),
        "date": getattr(p, "acceptance_doc_date", None),
        "amount": _dec(getattr(p, "acceptance_doc_amount", None)),
    }


def sync_scalars(p) -> None:
    """Пишет derived_scalars(p) в 4 колонки-кэш acceptance_doc_name/number/
    date/amount — ЕДИНСТВЕННОЕ разрешённое место записи в них (координатор,
    2026-09-07): report-builder (field_registry.py/pivot_engine.py) читает их
    как сырые SQL-колонки и не умеет вычислять derived_scalars() на лету.
    Вызывается автоматически из add_doc/remove_doc/replace_docs — отдельно
    звать обычно не нужно, разве что после ручной правки acceptance_docs в
    обход этих трёх функций (см. purchase_import_parser.py — новый Purchase
    ещё не имеет ORM-истории для add_doc/replace_docs)."""
    derived = derived_scalars(p)
    p.acceptance_doc_name = derived["name"]
    p.acceptance_doc_number = derived["number"]
    p.acceptance_doc_date = derived["date"]
    p.acceptance_doc_amount = derived["amount"]


def total_amount(p) -> Optional[Decimal]:
    """Σ amount по ВСЕМ документам acceptance_docs; фолбэк на legacy
    acceptance_doc_amount, если JSONB пуст/все amount пусты."""
    docs = list(getattr(p, "acceptance_docs", None) or [])
    total = sum_docs_amount(docs)
    if total is not None:
        return total
    return _dec(getattr(p, "acceptance_doc_amount", None))
