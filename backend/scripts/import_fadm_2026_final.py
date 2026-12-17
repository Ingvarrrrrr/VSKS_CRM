"""Импортёр субсидии «ФАДМ 2026 - финал» из листа GoodsService.

Использование:
    py -3.13 backend/scripts/import_fadm_2026_final.py --dry-run
    py -3.13 backend/scripts/import_fadm_2026_final.py --file path/to/goodsservice.xlsx --dry-run
    py -3.13 backend/scripts/import_fadm_2026_final.py --yes
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import urllib.request
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "1X9kt-wOtLWMjaMWds7y9IWQrLFIJ25cOYeYatVP4Bi0/export?format=xlsx&gid=1195580065"
)
DEFAULT_FILE = Path(
    r"C:\Users\1\.gemini\antigravity\brain\f48836ef-f1dd-4cb7-a832-e05928b0d2ac\scratch\fadm_2026_goodsservice.xlsx"
)

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from scripts.fadm_2026_parse_helpers import (  # noqa: E402
    LIMIT_MARKER,
    _PLACEHOLDER_TEXT,
    bootstrap_env,
    cat_key,
    clean_inn,
    clean_text,
    detect_columns,
    map_contract_type,
    map_item_type,
    parse_bool,
    parse_date,
    resolve_months,
    to_float,
)

bootstrap_env()

from app.services.feo_payroll import is_payroll_name  # noqa: E402
from app.services.forecast_engine import quarters_from_months, round2  # noqa: E402
from scripts.fadm_2026_db import (  # noqa: E402, F401
    build_historical_profile_from_parsed,
    generate_forecast_from_goodsservice,
    import_to_db,
)


def parse_goodsservice_sheet(
    xlsx_bytes: bytes,
    *,
    target_year: int = 2026,
    subsidy_name: str = "ФАДМ 2026 - финал",
) -> Dict[str, Any]:
    """Парсит лист GoodsService без БД: категории ФЭО, закупки, помесячную историю и сводку."""
    wb = load_workbook(BytesIO(xlsx_bytes), read_only=True, data_only=True)
    try:
        ws = wb["GoodsService"] if "GoodsService" in wb.sheetnames else wb.active
        all_rows = list(ws.iter_rows(min_row=3, values_only=True))
    finally:
        wb.close()

    if not all_rows:
        raise ValueError("Лист GoodsService пуст")

    header_row = all_rows[0]
    headers = [clean_text(h) for h in header_row if clean_text(h)]
    cols = detect_columns(header_row)

    def cell(row: Tuple[Any, ...], key: str) -> Any:
        idx = cols[key]
        return row[idx] if idx < len(row) else None

    categories: List[Dict[str, Any]] = []
    cat_index: Dict[Tuple[int, Optional[int], str], int] = {}

    def ensure_cat(name: str, level: int, parent_id: Optional[int], full_path: str) -> int:
        key = (level, parent_id, cat_key(name))
        if key in cat_index:
            return cat_index[key]
        cid = len(categories) + 1
        categories.append({
            "id": cid,
            "parent_id": parent_id,
            "level": level,
            "name": clean_text(name),
            "full_name": full_path,
            "code": None,
            "is_payroll": bool(is_payroll_name(name)),
            "planned_budget": 0.0,
            "contracting_total": 0.0,
            "payment_total": 0.0,
        })
        cat_index[key] = cid
        return cid

    history_by_category: Dict[int, Dict[str, Any]] = {}

    def ensure_hist(cid: int) -> Dict[str, Any]:
        if cid not in history_by_category:
            cat = categories[cid - 1]
            history_by_category[cid] = {
                "id": cid,
                "name": cat["name"],
                "full_name": cat["full_name"],
                "level": cat["level"],
                "parent_id": cat["parent_id"],
                "is_payroll": cat["is_payroll"],
                "contracting_months": [0.0] * 12,
                "payment_months": [0.0] * 12,
                "contracting_total": 0.0,
                "payment_total": 0.0,
            }
        return history_by_category[cid]

    purchases_map: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    framework_limits: Dict[Tuple[str, str], float] = {}
    skipped_ceilings = 0
    rows_total = 0
    items_count = 0
    total_planned = 0.0
    total_c_months = [0.0] * 12
    total_p_months = [0.0] * 12

    for row_idx, row in enumerate(all_rows[1:], start=4):
        if all(v is None for v in row[:20]):
            continue
        rows_total += 1

        c_kind_raw = clean_text(cell(row, "contract_kind"))
        purchase_no = clean_text(cell(row, "purchase_no"))
        if purchase_no.endswith(".0"):
            purchase_no = purchase_no[:-2]
        order_no = clean_text(cell(row, "order_no"))
        if order_no.endswith(".0"):
            order_no = order_no[:-2]
        contractor_raw = clean_text(cell(row, "contractor"))
        inn = clean_inn(cell(row, "inn"))
        supplier_key = inn or cat_key(contractor_raw) or "unknown"

        if LIMIT_MARKER in order_no.lower() or LIMIT_MARKER in c_kind_raw.lower():
            skipped_ceilings += 1
            lim = max(to_float(cell(row, "final_sum")), to_float(cell(row, "plan_sum")))
            if lim > 0 and purchase_no:
                framework_limits[(supplier_key, purchase_no)] = lim
            continue

        l1 = clean_text(cell(row, "feo_l1"))
        l2 = clean_text(cell(row, "feo_l2"))
        l3 = clean_text(cell(row, "feo_l3"))
        parent_id: Optional[int] = None
        parts: List[str] = []
        if l1:
            parts.append(l1)
            parent_id = ensure_cat(l1, 1, None, l1)
        if l2:
            parts.append(l2)
            parent_id = ensure_cat(l2, 2, parent_id, " / ".join(parts))
        if l3:
            parts.append(l3)
            parent_id = ensure_cat(l3, 3, parent_id, " / ".join(parts))
        if parent_id is None:
            parent_id = ensure_cat("Не распределено", 1, None, "Не распределено")
        cat_id = parent_id

        plan_sum = round2(to_float(cell(row, "plan_sum")))
        final_sum = round2(to_float(cell(row, "final_sum")))
        ordered_amt = round2(to_float(cell(row, "ordered_amt")))
        paid_amt = round2(to_float(cell(row, "paid_amt")))
        c_amt = ordered_amt if ordered_amt > 0 else (paid_amt if paid_amt > 0 else 0.0)
        p_amt = paid_amt
        planned_row = final_sum if final_sum > 0 else plan_sum
        total_planned = round2(total_planned + planned_row)

        c_month, c_dt, p_month, p_dt = resolve_months(
            cell(row, "contract_date"),
            cell(row, "quarter"),
            cell(row, "act_docs"),
            cell(row, "payment_date"),
            cell(row, "paid_exec_date"),
            cell(row, "planned_pay_month"),
            cell(row, "pay_month_num"),
            target_year,
        )
        if c_amt > 0 and c_month is None:
            c_month = 12
        if p_amt > 0 and p_month is None:
            p_month = c_month or 12

        hist = ensure_hist(cat_id)
        categories[cat_id - 1]["planned_budget"] = round2(categories[cat_id - 1]["planned_budget"] + planned_row)
        if c_amt > 0 and c_month:
            hist["contracting_months"][c_month - 1] = round2(hist["contracting_months"][c_month - 1] + c_amt)
            total_c_months[c_month - 1] = round2(total_c_months[c_month - 1] + c_amt)
        if p_amt > 0 and p_month:
            hist["payment_months"][p_month - 1] = round2(hist["payment_months"][p_month - 1] + p_amt)
            total_p_months[p_month - 1] = round2(total_p_months[p_month - 1] + p_amt)

        contract_type = map_contract_type(c_kind_raw)
        is_framework = contract_type != "single"
        order_key = order_no if is_framework else ""
        p_key = (contract_type, supplier_key, purchase_no or f"row_{row_idx}", order_key)

        item_name = clean_text(cell(row, "item_name")) or clean_text(cell(row, "subject")) or f"Позиция {row_idx}"
        subject = clean_text(cell(row, "subject")) or item_name
        qty = to_float(cell(row, "qty")) or 1.0
        unit = clean_text(cell(row, "unit")) or "шт"
        plan_price = round2(to_float(cell(row, "plan_price")))
        final_price = round2(to_float(cell(row, "final_price")))
        c_no = clean_text(cell(row, "contract_no"))
        if c_no.lower() in _PLACEHOLDER_TEXT:
            c_no = ""
        p_doc = clean_text(cell(row, "payment_doc_no"))
        if p_doc.endswith(".0"):
            p_doc = p_doc[:-2]
        if p_doc.lower() in _PLACEHOLDER_TEXT or "не проход" in p_doc.lower():
            p_doc = ""
        p_purpose = clean_text(cell(row, "payment_purpose"))
        if p_purpose.lower() in _PLACEHOLDER_TEXT:
            p_purpose = ""

        q_int = int(to_float(cell(row, "quarter")))
        q_val = q_int if 1 <= q_int <= 4 else None
        planned_dt = parse_date(cell(row, "planned_pay_month"))
        if planned_dt and planned_dt.year != target_year:
            planned_dt = None

        paid_flag = parse_bool(cell(row, "paid")) or p_amt > 0
        delivered_flag = parse_bool(cell(row, "delivered"))
        signed_flag = parse_bool(cell(row, "signed")) or c_amt > 0
        status = "paid" if paid_flag else ("delivered" if delivered_flag else ("contracted" if signed_flag else "wishes"))

        item_dict = {
            "row_number": row_idx,
            "item_name": item_name[:1000],
            "item_type": map_item_type(clean_text(cell(row, "goods_services"))),
            "feo_category_id": cat_id,
            "quantity": qty,
            "unit": unit[:50],
            "planned_unit_price": plan_price,
            "planned_total": plan_sum,
            "final_unit_price": final_price or plan_price,
            "final_total": final_sum or plan_sum,
            "contracting_amount": c_amt,
            "payment_amount": p_amt,
            "payment_date": p_dt,
            "payment_month": p_month,
            "payment_doc_number": p_doc[:100] if p_doc else None,
            "payment_purpose": p_purpose[:500] if p_purpose else None,
        }
        items_count += 1

        if p_key not in purchases_map:
            src_key = f"gs:{supplier_key}:{purchase_no or row_idx}"
            if is_framework and order_no:
                src_key = f"{src_key}:{order_no}"
            purchases_map[p_key] = {
                "source_key": src_key[:200],
                "row_number": row_idx,
                "purchase_number": int(purchase_no) if purchase_no.isdigit() else None,
                "purchase_no_raw": purchase_no,
                "order_number": order_no[:100] if order_no else None,
                "contract_kind": c_kind_raw or "Разовый",
                "contract_type": contract_type,
                "contract_group_key": (supplier_key, purchase_no),
                "framework_limit": framework_limits.get((supplier_key, purchase_no)),
                "contractor_name": contractor_raw or "Не указан",
                "contractor_inn": inn,
                "contract_number": c_no[:100] if c_no else None,
                "contract_date": c_dt,
                "feo_category_id": cat_id,
                "subject": subject[:500],
                "item_name": item_name[:500],
                "item_type": item_dict["item_type"],
                "status": status,
                "confirmed": bool(cell(row, "confirmed") is True or parse_bool(cell(row, "confirmed"))),
                "commitment_quarter": q_val,
                "planned_payment_month": planned_dt,
                "contracting_amount": 0.0,
                "planned_amount": 0.0,
                "payment_amount": 0.0,
                "contracting_month": c_month,
                "payment_date": p_dt,
                "payment_doc_number": p_doc[:100] if p_doc else None,
                "items": [],
            }

        pur = purchases_map[p_key]
        pur["items"].append(item_dict)
        pur["planned_amount"] = round2(pur["planned_amount"] + planned_row)
        pur["contracting_amount"] = round2(pur["contracting_amount"] + c_amt)
        pur["payment_amount"] = round2(pur["payment_amount"] + p_amt)
        if not pur["contract_number"] and c_no:
            pur["contract_number"] = c_no[:100]
        if not pur["contract_date"] and c_dt:
            pur["contract_date"] = c_dt
        if not pur["payment_date"] and p_dt:
            pur["payment_date"] = p_dt

    purchases = list(purchases_map.values())
    for pur in purchases:
        if pur["framework_limit"] is None:
            pur["framework_limit"] = framework_limits.get(pur["contract_group_key"])

    for cat in categories:
        ensure_hist(cat["id"])
    for lvl in (3, 2):
        for cat in categories:
            if cat["level"] == lvl and cat["parent_id"]:
                ch_h = history_by_category[cat["id"]]
                pa_h = history_by_category[cat["parent_id"]]
                for m in range(12):
                    pa_h["contracting_months"][m] = round2(pa_h["contracting_months"][m] + ch_h["contracting_months"][m])
                    pa_h["payment_months"][m] = round2(pa_h["payment_months"][m] + ch_h["payment_months"][m])
                categories[cat["parent_id"] - 1]["planned_budget"] = round2(
                    categories[cat["parent_id"] - 1]["planned_budget"] + cat["planned_budget"]
                )

    for cid, h in history_by_category.items():
        h["contracting_total"] = round2(sum(h["contracting_months"]))
        h["payment_total"] = round2(sum(h["payment_months"]))
        categories[cid - 1]["contracting_total"] = h["contracting_total"]
        categories[cid - 1]["payment_total"] = h["payment_total"]

    summary = {
        "subsidy_name": subsidy_name,
        "target_year": target_year,
        "headers_count": len(headers),
        "rows_total": rows_total,
        "categories_count": len(categories),
        "purchases_count": len(purchases),
        "items_count": items_count,
        "skipped_framework_ceilings": skipped_ceilings,
        "total_planned": round2(total_planned),
        "total_contracting": round2(sum(total_c_months)),
        "total_payment": round2(sum(total_p_months)),
        "contracting_months": [round2(x) for x in total_c_months],
        "payment_months": [round2(x) for x in total_p_months],
        "contracting_quarters": quarters_from_months(total_c_months),
        "payment_quarters": quarters_from_months(total_p_months),
    }
    return {
        "headers": headers,
        "categories": categories,
        "purchases": purchases,
        "history_by_category": history_by_category,
        "summary": summary,
    }


def _load_source_bytes(file_path: Optional[Path], url: str) -> bytes:
    if file_path is not None and file_path.is_file():
        return file_path.read_bytes()
    with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310
        return resp.read()


def main() -> None:
    parser = argparse.ArgumentParser(description="Импортёр субсидии «ФАДМ 2026 - финал» из GoodsService")
    parser.add_argument("--url", default=DEFAULT_URL, help="URL экспорта Google Sheets в .xlsx")
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE if DEFAULT_FILE.is_file() else None)
    parser.add_argument("--name", default="ФАДМ 2026 - финал")
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--dry-run", action="store_true", help="Только парсинг и сводка без записи в БД")
    parser.add_argument("--yes", action="store_true", help="Выполнить идемпотентную запись в БД")
    args = parser.parse_args()

    raw_bytes = _load_source_bytes(args.file, args.url)
    parsed = parse_goodsservice_sheet(raw_bytes, target_year=args.year, subsidy_name=args.name)
    s = parsed["summary"]
    print(
        f"[{s['subsidy_name']}] строк={s['rows_total']}, категорий={s['categories_count']}, "
        f"закупок={s['purchases_count']}, позиций={s['items_count']}, "
        f"пропущено рамочных потолков={s['skipped_framework_ceilings']}"
    )
    print(f"Контрактация: {s['total_contracting']:,.2f} ₽ | Q1-Q4={s['contracting_quarters']}")
    print(f"Оплата:       {s['total_payment']:,.2f} ₽ | Q1-Q4={s['payment_quarters']}")

    if args.yes and not args.dry_run:
        res = asyncio.run(import_to_db(parsed, name=args.name, year=args.year))
        print("БД обновлена:", res)
    else:
        print("Режим --dry-run: запись в БД не выполнялась.")


if __name__ == "__main__":
    main()
