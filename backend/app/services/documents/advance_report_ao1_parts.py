"""Вспомогательные части и стили для генератора унифицированной формы АО-1 (ОКУД 0302001):
- общие стили и хелперы форматирования
- построение строк оборотной стороны АО-1 по чекам (с разбивкой при разных debit_account)
- построение Листа 2 «Позиции (для 1С)»
"""
from __future__ import annotations

from typing import Any, Optional

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from app.services.documents.advance_amount import item_amount
from app.services.documents.advance_events_context import (
    NO_EVENT_LABEL,
    resolve_advance_item_kind_label,
    resolve_item_contractor_full_name,
    resolve_item_event,
)
from app.services.documents.formatting import _fmt_date

THIN_SIDE = Side(style="thin", color="000000")
AO1_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
HEADER_FILL = PatternFill(start_color="E9EDF4", end_color="E9EDF4", fill_type="solid")
TOTAL_FILL = PatternFill(start_color="F5F7FA", end_color="F5F7FA", fill_type="solid")

FONT_REG = Font(name="Times New Roman", size=9)
FONT_SMALL = Font(name="Times New Roman", size=8)
FONT_BOLD = Font(name="Times New Roman", size=9, bold=True)
FONT_TITLE = Font(name="Times New Roman", size=12, bold=True)
FONT_SHEET2_HDR = Font(name="Arial", size=10, bold=True)
FONT_SHEET2 = Font(name="Arial", size=10)


def safe_rel(obj: Any, attr: str) -> Any:
    if obj is None:
        return None
    if hasattr(obj, "_sa_instance_state"):
        return obj.__dict__.get(attr)
    return getattr(obj, attr, None)


def round2(val: float) -> float:
    return round(float(val or 0.0), 2)


def rub_kop(val: float) -> tuple[int, int]:
    total_kop = round(round2(val) * 100)
    return total_kop // 100, total_kop % 100


def fmt_rub_kop_str(val: float) -> str:
    rub, kop = rub_kop(val)
    return f"{rub:,} руб. {kop:02d} коп.".replace(",", " ")


def style_range(
    ws,
    min_row: int,
    max_row: int,
    min_col: int,
    max_col: int,
    *,
    font=None,
    border=None,
    fill=None,
    alignment=None,
    num_format: str | None = None,
) -> None:
    for r in range(min_row, max_row + 1):
        for c in range(min_col, max_col + 1):
            cell = ws.cell(row=r, column=c)
            if font is not None:
                cell.font = font
            if border is not None:
                cell.border = border
            if fill is not None:
                cell.fill = fill
            if alignment is not None:
                cell.alignment = alignment
            if num_format is not None:
                cell.number_format = num_format


def build_reverse_rows(
    items: list[Any],
    receipts: list[Any],
    purchase: Any,
    event_names: dict[int, str],
    contractor_names: dict[int, str],
) -> list[dict[str, Any]]:
    """Строит строки оборотной стороны АО-1 по чекам с разбивкой при разных debit_account."""
    receipts_by_id = {getattr(r, "id", None): r for r in receipts if getattr(r, "id", None) is not None}
    items_by_receipt: dict[Optional[int], list[Any]] = {}
    for it in items:
        rid = getattr(it, "receipt_id", None)
        if rid not in receipts_by_id:
            rid = None
        items_by_receipt.setdefault(rid, []).append(it)

    rows: list[dict[str, Any]] = []
    ordered_rids = [getattr(r, "id", None) for r in receipts if getattr(r, "id", None) in items_by_receipt]
    if None in items_by_receipt:
        ordered_rids.append(None)

    for rid in ordered_rids:
        r_items = items_by_receipt.get(rid) or []
        if not r_items:
            continue
        receipt = receipts_by_id.get(rid) if rid is not None else None
        by_debit: dict[str, list[Any]] = {}
        debit_order: list[str] = []
        for it in r_items:
            d_acc = (getattr(it, "debit_account", None) or "").strip()
            if d_acc not in by_debit:
                by_debit[d_acc] = []
                debit_order.append(d_acc)
            by_debit[d_acc].append(it)

        for d_acc in debit_order:
            grp_items = by_debit[d_acc]
            grp_sum = round2(sum(item_amount(it) for it in grp_items))

            doc_date = ""
            doc_num = ""
            seller = ""
            if receipt is not None:
                dt = getattr(receipt, "receipt_datetime", None)
                doc_date = _fmt_date(dt.date() if hasattr(dt, "date") else dt)
                fd = getattr(receipt, "fiscal_document_number", None)
                doc_num = str(fd) if fd is not None else f"#{receipt.id}"
                seller = (getattr(receipt, "seller_name", None) or "").strip()
            if not seller:
                seller = resolve_item_contractor_full_name(grp_items[0], contractor_names=contractor_names)

            names_preview = "; ".join(
                (getattr(it, "item_name", None) or "").strip()
                for it in grp_items[:3]
                if (getattr(it, "item_name", None) or "").strip()
            )
            if len(grp_items) > 3:
                names_preview += f" (+{len(grp_items) - 3})"

            ev_labels = []
            for it in grp_items:
                ev_id, ev_name = resolve_item_event(it, purchase, event_names=event_names)
                if (ev_id is not None or ev_name != NO_EVENT_LABEL) and ev_name not in ev_labels:
                    ev_labels.append(ev_name)
            kosgu_list = sorted({(getattr(it, "kosgu_code", None) or "").strip() for it in grp_items if (getattr(it, "kosgu_code", None) or "").strip()})
            okpd2_list = sorted({(getattr(it, "okpd2_code", None) or "").strip() for it in grp_items if (getattr(it, "okpd2_code", None) or "").strip()})

            desc_parts = []
            if receipt is None:
                desc_parts.append("Без чека / прочие расходы")
            else:
                desc_parts.append(f"Кассовый чек ({seller})" if seller else "Кассовый чек")
            if names_preview:
                desc_parts.append(names_preview)
            if ev_labels:
                desc_parts.append(f"Мероприятие: {', '.join(ev_labels)}")
            codes_meta = []
            if kosgu_list:
                codes_meta.append(f"КОСГУ {', '.join(kosgu_list)}")
            if okpd2_list:
                codes_meta.append(f"ОКПД2 {', '.join(okpd2_list)}")
            if codes_meta:
                desc_parts.append("[" + "; ".join(codes_meta) + "]")

            rows.append({
                "num": len(rows) + 1,
                "doc_date": doc_date,
                "doc_num": doc_num,
                "description": " — ".join(desc_parts),
                "amount_report": grp_sum,
                "amount_accepted": grp_sum,
                "debit_account": d_acc,
            })
    return rows


def populate_1c_sheet(
    ws,
    p: Any,
    items: list[Any],
    receipts: list[Any],
    *,
    event_names: dict[int, str],
    contractor_names: dict[int, str],
    contractor_inns: dict[int, str],
    feo_names: dict[int, str],
    total_spent: float,
) -> None:
    """Заполняет Лист 2 «Позиции (для 1С)» — плоскую таблицу по каждой оставшейся PurchaseItem."""
    ws.title = "Позиции (для 1С)"
    ws.sheet_view.showGridLines = True

    headers = [
        "№", "Чек (№ ФД)", "Дата чека", "Контрагент", "ИНН контрагента",
        "Наименование", "Тип", "Ед. изм.", "Кол-во", "Цена", "Сумма",
        "ОКПД2", "КОСГУ", "Счёт дебета", "Мероприятие", "Категория ФЭО",
    ]
    ws.append(headers)
    style_range(
        ws, 1, 1, 1, len(headers),
        font=FONT_SHEET2_HDR, border=AO1_BORDER, fill=HEADER_FILL,
        alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
    )
    ws.row_dimensions[1].height = 24

    receipts_by_id = {getattr(r, "id", None): r for r in receipts if getattr(r, "id", None) is not None}
    for idx, it in enumerate(items, start=1):
        rid = getattr(it, "receipt_id", None)
        receipt = receipts_by_id.get(rid)
        fd_str = ""
        r_date_str = ""
        if receipt is not None:
            fd = getattr(receipt, "fiscal_document_number", None)
            fd_str = str(fd) if fd is not None else f"#{receipt.id}"
            dt = getattr(receipt, "receipt_datetime", None)
            r_date_str = _fmt_date(dt.date() if hasattr(dt, "date") else dt)

        ctr_name = resolve_item_contractor_full_name(it, contractor_names=contractor_names)
        cid = getattr(it, "contractor_id", None)
        ctr_inn = (contractor_inns.get(cid) if cid in contractor_inns else None) or (getattr(it, "contractor_inn", None) or "")
        kind_label = resolve_advance_item_kind_label(getattr(it, "item_type", None), product=safe_rel(it, "product"))
        ev_id, ev_name = resolve_item_event(it, p, event_names=event_names)
        ev_out = ev_name if (ev_id is not None or ev_name != NO_EVENT_LABEL) else ""
        fc_id = getattr(it, "feo_category_id", None) or getattr(p, "feo_category_id", None)
        feo_cat_obj = safe_rel(it, "feo_category")
        feo_out = (
            (feo_names.get(fc_id) if fc_id and fc_id in feo_names else None)
            or (getattr(feo_cat_obj, "name", "") if feo_cat_obj else "")
            or ""
        )

        qty_val = float(getattr(it, "quantity", None) or 0)
        price_val = float(getattr(it, "unit_price", None) or 0)
        amt_val = round2(item_amount(it))

        row = [
            idx, fd_str, r_date_str, ctr_name, ctr_inn,
            (getattr(it, "item_name", None) or "").strip(), kind_label,
            (getattr(it, "unit", None) or "").strip(), qty_val, price_val, amt_val,
            (getattr(it, "okpd2_code", None) or "").strip(),
            (getattr(it, "kosgu_code", None) or "").strip(),
            (getattr(it, "debit_account", None) or "").strip(),
            ev_out, feo_out,
        ]
        ws.append(row)
        r_idx = ws.max_row
        style_range(ws, r_idx, r_idx, 1, len(headers), font=FONT_SHEET2, border=AO1_BORDER)
        ws.cell(r_idx, 9).number_format = "#,##0.####"
        ws.cell(r_idx, 10).number_format = "#,##0.00"
        ws.cell(r_idx, 11).number_format = "#,##0.00"

    tot_row_idx = ws.max_row + 1
    ws.cell(tot_row_idx, 1, "Итого")
    ws.cell(tot_row_idx, 11, total_spent)
    style_range(ws, tot_row_idx, tot_row_idx, 1, len(headers), font=FONT_SHEET2_HDR, border=AO1_BORDER, fill=TOTAL_FILL)
    ws.cell(tot_row_idx, 11).number_format = "#,##0.00"

    col_widths = [5, 13, 12, 28, 15, 34, 10, 10, 10, 13, 14, 14, 10, 13, 24, 24]
    for col_i, w in enumerate(col_widths, start=1):
        ws.column_dimensions[ws.cell(1, col_i).column_letter].width = w
