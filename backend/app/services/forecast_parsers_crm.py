"""Парсеры CRM-шаблона ФЭО и загрузки дерева субсидии из БД (+ общие хелперы)."""
from __future__ import annotations

import re
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.services.feo_import_file_loader import detect_feo_columns_from_headers
from app.services.feo_payroll import is_payroll_name
from app.services.semantic_embedder import classify_feo_item


def to_float(val: Any) -> Tuple[float, bool]:
    """Преобразует значение ячейки в float. Возвращает (число, was_excel_error)."""
    if val is None or isinstance(val, bool):
        return 0.0, False
    if isinstance(val, (int, float)):
        return float(val), False
    s = str(val).strip()
    if not s:
        return 0.0, False
    if s.startswith("#"):
        return 0.0, True
    s = s.replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(s), False
    except ValueError:
        return 0.0, False


def clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s.startswith("#") else re.sub(r"\s+", " ", s)


def recompute_group_totals(items: List[Dict[str, Any]]) -> None:
    children_map: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        pid = it.get("parent_temp_id")
        if pid:
            children_map.setdefault(pid, []).append(it)
    for it in reversed(items):
        ch = children_map.get(it["temp_id"])
        if ch:
            it["is_group"] = True
            it["annual_plan"] = round(sum(c["annual_plan"] for c in ch), 2)


def parse_crm_feo_excel(content: bytes) -> Dict[str, Any]:
    """Парсит стандартный Excel ФЭО формы VSKS_CRM."""
    wb = load_workbook(BytesIO(content), data_only=True)
    try:
        valid = [s for s in wb.sheetnames if hasattr(wb[s], "iter_rows")]
        if not valid:
            raise ValueError("Файл не содержит табличных листов")
        sheet_name = next((s for s in valid if "фэо" in s.lower() or "категори" in s.lower()), valid[0])
        rows = [list(r) for r in wb[sheet_name].iter_rows(values_only=True)]
    finally:
        wb.close()

    if len(rows) < 2:
        raise ValueError("Файл пустой")

    header_idx = 0
    for i, row in enumerate(rows[:6]):
        joined = " ".join(clean_str(c).lower() for c in row)
        if "уровень 2" in joined or "направление расходов" in joined or "наименование позиции" in joined:
            header_idx = i
            break

    raw_headers = [clean_str(h).lower() for h in rows[header_idx]]
    cols = detect_feo_columns_from_headers(raw_headers)
    c_l2, c_l3, c_l4, c_l4b, c_l5 = cols["c_lvl2"], cols["c_lvl3"], cols["c_lvl4"], cols["c_lvl4b"], cols["c_lvl5"]
    amt_cols = [
        cols.get("c_row_plan_sum"), cols.get("c_item_amt"), cols.get("c_row_feo_sum"),
        cols.get("c_budget"), cols.get("c_plan_sum_lvl4"), cols.get("c_plan_sum_lvl3"),
        cols.get("c_plan_sum_lvl2"), cols.get("c_feo_sum_lvl4"), cols.get("c_feo_sum_lvl3"),
        cols.get("c_feo_sum_lvl2"),
    ]
    c_type = cols.get("c_item_type")
    c_note = cols.get("c_comment")
    c_code = cols.get("c_code")

    items: List[Dict[str, Any]] = []
    node_cache: Dict[Tuple[Optional[str], str], Dict[str, Any]] = {}
    seq = 0

    def _ensure_group(parent_tid: Optional[str], name: str, level: int) -> str:
        nonlocal seq
        key = (parent_tid, name.lower())
        if key in node_cache:
            return node_cache[key]["temp_id"]
        seq += 1
        tid = f"crm_{seq}"
        it_type, mode = classify_feo_item(name)
        g = {
            "temp_id": tid, "parent_temp_id": parent_tid, "sort_order": seq,
            "code": None, "name": name, "level": level, "is_group": True,
            "item_type": it_type, "default_mode": mode, "annual_plan": 0.0,
            "raw_note": None, "unit": None, "quantity": None, "unit_price": None,
            "source_sheet": sheet_name,
        }
        items.append(g)
        node_cache[key] = g
        return tid

    for row in rows[header_idx + 1:]:
        def _cell(c_idx: Optional[int]) -> str:
            return clean_str(row[c_idx]) if c_idx is not None and c_idx < len(row) else ""

        levels = [v for v in (_cell(c_l2), _cell(c_l3), _cell(c_l4), _cell(c_l4b)) if v]
        item_name = _cell(c_l5)
        if not levels and not item_name:
            continue

        amount = 0.0
        for ac in amt_cols:
            if ac is not None and ac < len(row):
                val, _ = to_float(row[ac])
                if val > 0:
                    amount = round(val, 2)
                    break

        parent_tid: Optional[str] = None
        if item_name:
            for lvl_i, gname in enumerate(levels, start=1):
                parent_tid = _ensure_group(parent_tid, gname, lvl_i)
            leaf_name = item_name
            leaf_level = len(levels) + 1
        else:
            for lvl_i, gname in enumerate(levels[:-1], start=1):
                parent_tid = _ensure_group(parent_tid, gname, lvl_i)
            leaf_name = levels[-1]
            leaf_level = len(levels)

        seq += 1
        raw_t = _cell(c_type).lower()
        note = _cell(c_note)
        it_type, mode = classify_feo_item(leaf_name, note)
        if "товар" in raw_t and it_type != "payroll":
            it_type = "goods"
        elif ("услуг" in raw_t or "работ" in raw_t) and it_type != "payroll":
            it_type = "services"

        items.append({
            "temp_id": f"crm_{seq}", "parent_temp_id": parent_tid, "sort_order": seq,
            "code": _cell(c_code) or None, "name": leaf_name, "level": leaf_level,
            "is_group": False, "item_type": it_type, "default_mode": mode,
            "annual_plan": amount, "raw_note": note or None,
            "unit": _cell(cols.get("c_unit")) or None, "quantity": None,
            "unit_price": None, "source_sheet": sheet_name,
        })

    recompute_group_totals(items)
    total_plan = round(sum(it["annual_plan"] for it in items if not it["is_group"]), 2)
    return {
        "source_type": "crm_feo_excel",
        "target_year": None,
        "detected_years": [],
        "detected_currency_unit": "rub",
        "unit_multiplier": 1.0,
        "sheets_used": [sheet_name],
        "items_count": len(items),
        "total_amount": total_plan,
        "preview_items": items,
        "items": items,
        "total_annual_plan": total_plan,
        "warnings": [],
    }


async def load_subsidy_feo_items(db: AsyncSession, subsidy_id: int) -> List[Dict[str, Any]]:
    """Загружает дерево FeoCategory / FeoPlannedItem из существующей субсидии."""
    cats = (await db.execute(
        select(FeoCategory)
        .where(FeoCategory.subsidy_id == subsidy_id, FeoCategory.is_active.is_(True))
        .order_by(FeoCategory.level, FeoCategory.sort_order.nulls_last(), FeoCategory.id)
    )).scalars().all()
    if not cats:
        return []

    cat_ids = [c.id for c in cats]
    planned_items = (await db.execute(
        select(FeoPlannedItem)
        .where(FeoPlannedItem.feo_category_id.in_(cat_ids), FeoPlannedItem.is_active.is_(True))
        .order_by(FeoPlannedItem.sort_order.nulls_last(), FeoPlannedItem.id)
    )).scalars().all()

    items_by_cat: Dict[int, List[FeoPlannedItem]] = {}
    for pi in planned_items:
        items_by_cat.setdefault(pi.feo_category_id, []).append(pi)

    children_by_cat: Dict[Optional[int], List[FeoCategory]] = {}
    for c in cats:
        children_by_cat.setdefault(c.parent_id, []).append(c)

    out: List[Dict[str, Any]] = []
    seq = 0

    def _walk(cat: FeoCategory, parent_tid: Optional[str], level: int, inherited_payroll: bool) -> None:
        nonlocal seq
        seq += 1
        cat_tid = f"sub_cat_{cat.id}"
        is_pr = inherited_payroll or bool(cat.is_payroll) or is_payroll_name(cat.name)
        sub_cats = children_by_cat.get(cat.id, [])
        pos_list = items_by_cat.get(cat.id, [])
        has_children = bool(sub_cats or pos_list)

        cat_plan = 0.0
        if not has_children:
            if cat.plan_source == "manual_sum" and cat.manual_plan_amount is not None:
                cat_plan = float(cat.manual_plan_amount)
            elif cat.planned_quantity is not None and cat.planned_amount is not None:
                cat_plan = float(cat.planned_quantity) * float(cat.planned_amount)
            elif cat.budget is not None:
                cat_plan = float(cat.budget)

        it_type, mode = classify_feo_item(cat.name, cat.description or "")
        if is_pr:
            it_type, mode = "payroll", "uniform"

        out.append({
            "temp_id": cat_tid,
            "parent_temp_id": parent_tid,
            "sort_order": seq,
            "code": cat.code,
            "name": cat.name,
            "level": level,
            "is_group": has_children,
            "item_type": it_type,
            "default_mode": mode,
            "annual_plan": round(cat_plan, 2),
            "raw_note": cat.description,
            "unit": cat.unit,
            "quantity": None,
            "unit_price": None,
            "source_sheet": f"subsidy:{subsidy_id}",
            "source_category_id": cat.id,
        })
        for sc in sub_cats:
            _walk(sc, cat_tid, level + 1, is_pr)
        for pi in pos_list:
            seq += 1
            pi_amt = float(pi.amount) if pi.amount is not None else (
                float(pi.quantity or 0) * float(pi.unit_price or 0)
            )
            pi_type, pi_mode = classify_feo_item(pi.name, pi.notes or "")
            if is_pr:
                pi_type, pi_mode = "payroll", "uniform"
            elif (pi.item_type or "").lower() == "товар":
                pi_type = "goods"
            elif (pi.item_type or "").lower() in ("услуга", "работа"):
                pi_type = "services"
            if pi.payment_mode == "monthly":
                pi_mode = "uniform"
            out.append({
                "temp_id": f"sub_pi_{pi.id}",
                "parent_temp_id": cat_tid,
                "sort_order": seq,
                "code": None,
                "name": pi.name,
                "level": level + 1,
                "is_group": False,
                "item_type": pi_type,
                "default_mode": pi_mode,
                "annual_plan": round(pi_amt, 2),
                "raw_note": pi.notes,
                "unit": pi.unit,
                "quantity": float(pi.quantity) if pi.quantity is not None else None,
                "unit_price": float(pi.unit_price) if pi.unit_price is not None else None,
                "source_sheet": f"subsidy:{subsidy_id}",
                "source_category_id": cat.id,
            })

    for root_cat in children_by_cat.get(None, []):
        _walk(root_cat, None, 1, False)

    recompute_group_totals(out)
    return out
