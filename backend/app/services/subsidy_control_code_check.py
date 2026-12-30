"""Проверка кодов расходов (200=Услуга / 300=Товар), натуральная сортировка
номеров платежей и сопоставление кодов с закупкой плана.

ПРАВИЛО №6 (SSOT): переиспользует:
  - expense_code(), normalize_doc_number() — app/services/payment_basis.py
  - kind_of(), purchase_type_shares() — app/services/item_type_split.py
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

from app.models.expense_code import ExpenseCode
from app.models.feo_category import FeoCategory
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.services.item_type_split import KIND_GOODS, KIND_SERVICES, kind_of, purchase_type_shares
from app.services.payment_basis import expense_code as resolve_bp_expense_code, normalize_doc_number

KIND_LABELS = {
    KIND_GOODS: "Товар",
    KIND_SERVICES: "Услуга",
    "mixed": "Товар + Услуга",
}
_NUMERIC_EXPENSE_CODE_RE = re.compile(r"^\d{3,10}$")


def payment_number_sort_key(val: Optional[str]) -> tuple:
    """Ключ натуральной числовой сортировки номера платежа: 1, 2, ..., 10.
    Пустые значения в конец при сортировке по возрастанию.
    """
    s = (val or "").strip()
    if not s:
        return (1, (), "")
    parts = re.split(r"(\d+)", s)
    chunks: list[tuple[int, Any]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            chunks.append((0, int(part)))
        else:
            chunks.append((1, part.lower()))
    return (0, tuple(chunks), s.lower())


def normalize_payment_number(val: Optional[str]) -> str:
    """Нормализация номера платёжного поручения для сопоставления планов и выписки."""
    s = (val or "").strip()
    if not s or s in ("-", "—"):
        return ""
    s = re.sub(r"[№#]", "", s)
    norm = normalize_doc_number(s)
    if norm.isdigit():
        return norm.lstrip("0") or "0"
    return norm


def _clean_code_str(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"\.0+$", "", s)
    return s or None


def _strip_leading_zeros(code: Optional[str]) -> Optional[str]:
    c = _clean_code_str(code)
    if not c:
        return None
    return c.lstrip("0") or "0"


def extract_bp_expense_codes(bp: Any) -> tuple[Optional[str], Optional[str]]:
    """Извлекает (short_code, full_code) из строки выписки BankPayment."""
    raw_json = getattr(bp, "raw_json", None) or {}
    raw_short = None
    if isinstance(raw_json, dict):
        raw_short = (
            raw_json.get("КОД РАСХОДОВ")
            or raw_json.get("Код расходов")
            or raw_json.get("код расходов")
        )
    full_code = _clean_code_str(getattr(bp, "expense_code", None))
    if not full_code:
        full_code = _clean_code_str(resolve_bp_expense_code(bp))
    short_code = _clean_code_str(raw_short)
    if not short_code and full_code:
        short_code = full_code[:4] if len(full_code) >= 4 else full_code
    return short_code, full_code


def expected_kind_from_expense_code(
    short_code: Optional[str],
    full_code: Optional[str] = None,
    expense_code_kind: Optional[str] = None,
) -> Optional[str]:
    """Ожидаемый тип закупки по коду расходов выписки:
    200 / начинается на 2 (после снятия ведущих нулей, напр. 200, 221, 226) -> services ('Услуга');
    300 / начинается на 3 (напр. 300, 310, 346) -> goods ('Товар').
    """
    for candidate in (short_code, full_code):
        stripped = _strip_leading_zeros(candidate)
        if not stripped:
            continue
        if stripped.startswith("2"):
            return KIND_SERVICES
        if stripped.startswith("3"):
            return KIND_GOODS

    ek = (expense_code_kind or "").strip().lower()
    if ek in ("товар", "товары", "goods"):
        return KIND_GOODS
    if ek in ("услуга", "услуги", "работа", "работы", "services"):
        return KIND_SERVICES
    return None


def resolve_purchase_kind(purchase: Optional[Purchase], items: Iterable[PurchaseItem] = ()) -> Optional[str]:
    """Определяет тип закупки в плане ('goods' | 'services' | 'mixed' | None) через SSOT kind_of."""
    if purchase is None:
        return None
    pk = kind_of(getattr(purchase, "item_type", None))
    if pk in (KIND_GOODS, KIND_SERVICES):
        return pk
    item_list = list(items)
    if not item_list:
        return None
    shares = purchase_type_shares(item_list)
    if shares.goods > 0 and shares.services > 0:
        return "mixed"
    if shares.goods > 0:
        return KIND_GOODS
    if shares.services > 0:
        return KIND_SERVICES
    return None


def resolve_purchase_feo_name(
    purchase: Optional[Purchase],
    feo_map: Optional[dict[int, FeoCategory]] = None,
) -> Optional[str]:
    """Возвращает название категории ФЭО для purchase.feo_category_id."""
    if purchase is None:
        return None
    fid = getattr(purchase, "feo_category_id", None)
    cat = feo_map.get(fid) if (feo_map and fid is not None) else None
    if cat is None and hasattr(purchase, "__dict__"):
        cat = purchase.__dict__.get("feo_category")
    if cat is None:
        return None
    name = getattr(cat, "name", None)
    return str(name).strip() if name else None


def resolve_purchase_plan_code(
    purchase: Optional[Purchase],
    feo_map: Optional[dict[int, FeoCategory]] = None,
    code_map: Optional[dict[str, ExpenseCode]] = None,
) -> Optional[str]:
    """Извлекает код закупки/статьи из Purchase.treasury_code или FeoCategory.code."""
    if purchase is None:
        return None
    tc = _clean_code_str(getattr(purchase, "treasury_code", None))
    if tc:
        return tc
    if not feo_map:
        cat_obj = purchase.__dict__.get("feo_category") if hasattr(purchase, "__dict__") else None
        if cat_obj is not None:
            cat_code = _clean_code_str(getattr(cat_obj, "code", None))
            if cat_code and ((code_map and cat_code in code_map) or _NUMERIC_EXPENSE_CODE_RE.match(cat_code)):
                return cat_code
        return None
    cur_id = getattr(purchase, "feo_category_id", None)
    seen: set[int] = set()
    while cur_id is not None and cur_id in feo_map and cur_id not in seen:
        seen.add(cur_id)
        cat = feo_map[cur_id]
        cat_code = _clean_code_str(getattr(cat, "code", None))
        if cat_code:
            if (code_map and cat_code in code_map) or _NUMERIC_EXPENSE_CODE_RE.match(cat_code):
                return cat_code
        cur_id = getattr(cat, "parent_id", None)
    return None


def _codes_compatible(
    bp_short: Optional[str],
    bp_full: Optional[str],
    plan_code: Optional[str],
) -> bool:
    n_plan = _strip_leading_zeros(plan_code)
    if not n_plan:
        return True
    n_short = _strip_leading_zeros(bp_short)
    n_full = _strip_leading_zeros(bp_full)
    if not n_short and not n_full:
        return True
    if n_plan in (n_short, n_full):
        return True

    if n_full and len(n_full) >= 5 and len(n_plan) >= 5:
        return n_full == n_plan

    if n_plan in ("200", "300"):
        specific = n_full or n_short
        if specific and len(specific) >= 5:
            return specific.startswith(n_plan)
        if specific:
            return specific[0] == n_plan[0]

    if n_short in ("200", "300") and (not n_full or n_full == n_short):
        if len(n_plan) >= 5:
            return n_plan.startswith(n_short)
        return n_plan[0] == n_short[0]

    return False


def check_statement_code_and_kind(
    bp: Any,
    purchases: list[Purchase],
    purchase_items_map: Optional[dict[int, list[PurchaseItem]]] = None,
    feo_map: Optional[dict[int, FeoCategory]] = None,
    code_map: Optional[dict[str, ExpenseCode]] = None,
) -> dict[str, Any]:
    """Проверяет строку выписки:
    a) привязана ли оплата к плану закупок;
    b) ожидаемый тип по коду расходов (200/2xx=Услуга, 300/3xx=Товар);
    c) совпадение кода расходов выписки и типа с привязанной закупкой;
    d) возвращает статус ('ok'|'code_mismatch'|'kind_mismatch'|'plan_code_missing'|'unlinked') и пояснение.
    """
    short_code, full_code = extract_bp_expense_codes(bp)
    meta = code_map.get(full_code) if (code_map and full_code) else None
    expected_kind = expected_kind_from_expense_code(
        short_code, full_code, meta.kind if meta else None,
    )
    disp_code = short_code or full_code
    exp_label = KIND_LABELS.get(expected_kind) if expected_kind else None

    if not purchases:
        hint = f" (по выписке код {disp_code} — ожидается {exp_label})" if (disp_code and exp_label) else ""
        return {
            "code_check_status": "unlinked",
            "code_check_message": f"Оплата не привязана к закупке в плане{hint}",
            "bp_expense_code": full_code,
            "bp_expense_code_short": short_code,
            "bp_expected_kind": expected_kind,
            "bp_expected_kind_label": exp_label,
            "plan_code": None,
            "plan_feo_name": None,
            "plan_kind": None,
            "plan_kind_label": None,
        }

    items_map = purchase_items_map or {}
    plan_kinds: set[str] = set()
    plan_codes: list[str] = []
    plan_feo_names: list[str] = []
    for p in purchases:
        pk = resolve_purchase_kind(p, items_map.get(p.id, ()))
        if pk:
            plan_kinds.add(pk)
        pc = resolve_purchase_plan_code(p, feo_map, code_map)
        if pc and pc not in plan_codes:
            plan_codes.append(pc)
        fn = resolve_purchase_feo_name(p, feo_map)
        if fn and fn not in plan_feo_names:
            plan_feo_names.append(fn)

    if len(plan_kinds) > 1 or "mixed" in plan_kinds:
        plan_kind: Optional[str] = "mixed"
    elif len(plan_kinds) == 1:
        plan_kind = next(iter(plan_kinds))
    else:
        plan_kind = None

    plan_kind_label = KIND_LABELS.get(plan_kind) if plan_kind else None
    plan_code_str = ", ".join(plan_codes) if plan_codes else None
    plan_feo_name_str = ", ".join(plan_feo_names) if plan_feo_names else None

    kind_conflict = bool(
        expected_kind in (KIND_GOODS, KIND_SERVICES)
        and plan_kind in (KIND_GOODS, KIND_SERVICES, "mixed")
        and plan_kind != expected_kind
    )
    code_conflicts = [pc for pc in plan_codes if not _codes_compatible(short_code, full_code, pc)]

    if kind_conflict:
        msg = (
            f"Несоответствие 200/300: по выписке код {disp_code} ({exp_label}), "
            f"а в плане указан тип «{plan_kind_label}»"
        )
        if code_conflicts:
            msg += f"; код в плане ({', '.join(code_conflicts)}) не совпадает с кодом выписки ({full_code or short_code})"
        status = "kind_mismatch"
    elif code_conflicts:
        msg = (
            f"Код расходов в выписке ({full_code or short_code}) не совпадает "
            f"с кодом в плане ({', '.join(code_conflicts)})"
        )
        status = "code_mismatch"
    elif (full_code or short_code) and not plan_codes:
        msg = f"В плане не указан казначейский код статьи (выписка: {disp_code})"
        status = "plan_code_missing"
    else:
        if disp_code and exp_label:
            msg = f"Соответствует плану (код {disp_code} — {exp_label})"
        elif disp_code:
            msg = f"Соответствует плану (код {disp_code})"
        else:
            msg = "Привязано к закупке в плане"
        status = "ok"

    return {
        "code_check_status": status,
        "code_check_message": msg,
        "bp_expense_code": full_code,
        "bp_expense_code_short": short_code,
        "bp_expected_kind": expected_kind,
        "bp_expected_kind_label": exp_label,
        "plan_code": plan_code_str,
        "plan_feo_name": plan_feo_name_str,
        "plan_kind": plan_kind,
        "plan_kind_label": plan_kind_label,
    }
