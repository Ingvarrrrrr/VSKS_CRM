"""Экспорт контрольного листа субсидии в Excel — план
.planning/quick/2026-10-06-statement-control/PLAN.md, п.3:
GET /api/subsidies/{id}/payment-control/export.xlsx.

ПРАВИЛО №6 — данные те же, что строит GET /payment-control
(app/services/subsidy_payment_control.py::build_payment_control), второй
расчёт здесь не заводится — выгрузка только форматирует уже готовый dict.
"""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.services.subsidy_control_sheet import payment_number_sort_key

_HEADER_FILL = PatternFill(start_color="1E40AF", end_color="1E40AF", fill_type="solid")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_THIN_BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)

_STATUS_LABELS = {
    "match": "Совпало",
    "amount_mismatch": "Расхождение суммы",
    "registry_only": "Не привязано",
    "duplicate": "Дубль",
    "not_reconciled": "Статья не сверяется",
    "declared_unconfirmed": "Отмечено, не подтверждено",
    "purchases_only": "Только в закупках",
}

_CS_STATUS_LABELS = {
    "matched_ok": "Совпало",
    "matched_warn": "Расхождение",
    "missing_in_plan": "Нет в плане",
    "missing_in_statement": "Нет в выписке",
}


def _fill_control_sheet_tab(ws, control_sheet: dict, subsidy_name: str) -> None:
    summary = control_sheet.get("summary") or {}
    ws["A1"] = f"Контрольный лист «выписка ↔ план закупок» — {subsidy_name}"
    ws["A1"].font = Font(size=14, bold=True)
    ws.merge_cells("A1:P1")
    ws["A2"] = (
        f"В выписке: {summary.get('statement_count', 0)}; в плане: {summary.get('plan_count', 0)}; "
        f"совпало: {summary.get('matched_ok_count', 0)}; расхождений: {summary.get('matched_warn_count', 0)}; "
        f"ошибки кода/200↔300: {summary.get('code_mismatch_count', 0)}; "
        f"нет в плане: {summary.get('missing_in_plan_count', 0)}; нет в выписке: {summary.get('missing_in_statement_count', 0)}"
    )
    ws.merge_cells("A2:P2")

    headers = [
        "№ п/п", "Дата", "Статус сверки",
        "Получатель (выписка)", "ИНН (выписка)", "Сумма (выписка), ₽", "Код расходов (выписка)", "200/300 (выписка)",
        "Закупка (план)", "Номер листа", "Контрагент (план)", "Сумма (план), ₽", "Код (план)", "Тип (план)",
        "Разница, ₽", "Замечания и проверка кода",
    ]
    _header_row(ws, 4, headers)

    row_idx = 5
    for r in control_sheet.get("rows", []):
        st = r.get("statement") or {}
        pl = r.get("plan") or {}
        purchases = pl.get("purchases") or []
        reg_str = ", ".join((p.get("registry_number") or f"#{p.get('id')}") for p in purchases) or "—"
        ref_str = ", ".join(p.get("sheet_ref") for p in purchases if p.get("sheet_ref")) or "—"
        stmt_code = st.get("expense_code_short") or st.get("expense_code") or "—"
        if st.get("expense_code") and st.get("expense_code_short") and st.get("expense_code") != st.get("expense_code_short"):
            stmt_code = f"{st.get('expense_code_short')} ({st.get('expense_code')})"
        issues_txt = "; ".join(r.get("issues") or []) or r.get("code_check_message") or "—"

        vals = [
            r.get("payment_number") or "—",
            r.get("payment_date") or "—",
            _CS_STATUS_LABELS.get(r.get("status"), r.get("status") or "—"),
            st.get("payee_name") or "—",
            st.get("payee_inn") or "—",
            st.get("amount") if st else None,
            stmt_code,
            st.get("expected_kind_label") or "—",
            reg_str,
            ref_str,
            pl.get("contractor_name") or "—",
            pl.get("amount") if pl else None,
            pl.get("code") or "—",
            pl.get("kind_label") or "—",
            r.get("diff_amount") or 0,
            issues_txt,
        ]
        for col_i, v in enumerate(vals, 1):
            c = ws.cell(row=row_idx, column=col_i, value=v)
            c.border = _THIN_BORDER
            if col_i in (6, 12, 15) and v is not None:
                c.number_format = "#,##0.00"
        row_idx += 1

    widths = [12, 12, 18, 28, 14, 16, 18, 16, 18, 22, 26, 16, 14, 14, 14, 46]
    for col, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(col)].width = width


def _fill_rows_sheet(ws, data: dict, subsidy_name: str) -> None:
    totals = data.get("totals", {})
    ws["A1"] = f"Сверка по выписке — {subsidy_name}"
    ws["A1"].font = Font(size=14, bold=True)
    ws.merge_cells("A1:J1")
    ws["A2"] = (
        f"Привязано {totals.get('attached_count', 0)} из {totals.get('statement_count', 0)} платёжек; "
        f"не хватает {totals.get('unattached_count', 0)} на сумму "
        f"{totals.get('unattached_total', 0):,.2f} ₽".replace(",", " ")
    )
    ws.merge_cells("A2:J2")

    headers = ["№ п/п", "Дата", "Получатель", "ИНН", "Сумма, ₽", "Статья", "Статус сверки",
               "РЕЕ-закупка", "Номер закупки/заказа листа", "Разница, ₽"]
    _header_row(ws, 4, headers)

    sorted_rows = sorted(
        data.get("rows", []),
        key=lambda r: (payment_number_sort_key(r.get("payment_number")), r.get("payment_date") or ""),
    )
    row_idx = 5
    for r in sorted_rows:
        purchases = r.get("purchases") or []
        registry = ", ".join(p.get("registry_number") or str(p.get("id")) for p in purchases) or "—"
        sheet_ref = ", ".join(p.get("sheet_ref") for p in purchases if p.get("sheet_ref")) or "—"
        ws.cell(row=row_idx, column=1, value=r.get("payment_number") or "—")
        ws.cell(row=row_idx, column=2, value=r.get("payment_date") or "—")
        ws.cell(row=row_idx, column=3, value=r.get("payee_name") or "—")
        ws.cell(row=row_idx, column=4, value=r.get("payee_inn") or "—")
        ws.cell(row=row_idx, column=5, value=r.get("amount") or 0)
        ws.cell(row=row_idx, column=6, value=r.get("expense_name") or r.get("expense_code") or "—")
        ws.cell(row=row_idx, column=7, value=_STATUS_LABELS.get(r.get("status"), r.get("status")))
        ws.cell(row=row_idx, column=8, value=registry)
        ws.cell(row=row_idx, column=9, value=sheet_ref)
        ws.cell(row=row_idx, column=10, value=r.get("amount_diff") or 0)
        ws.cell(row=row_idx, column=5).number_format = "#,##0.00"
        ws.cell(row=row_idx, column=10).number_format = "#,##0.00"
        for col_i in range(1, len(headers) + 1):
            ws.cell(row=row_idx, column=col_i).border = _THIN_BORDER
        row_idx += 1

    for col, width in enumerate([12, 12, 28, 14, 14, 20, 20, 16, 26, 12], 1):
        ws.column_dimensions[get_column_letter(col)].width = width


def _header_row(ws, row: int, headers: list[str]) -> None:
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=h)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _THIN_BORDER


def build_payment_control_xlsx(data: dict, subsidy_name: str) -> BytesIO:
    wb = Workbook()

    # --- Лист 1: Контрольный лист (двусторонняя сверка, если передана) --
    ws = wb.active
    ws.title = "Контрольный лист"
    ws.sheet_view.showGridLines = True

    control_sheet = data.get("control_sheet")
    if control_sheet:
        _fill_control_sheet_tab(ws, control_sheet, subsidy_name)
        ws_rows = wb.create_sheet("Платёжки")
        ws_rows.sheet_view.showGridLines = True
        _fill_rows_sheet(ws_rows, data, subsidy_name)
    else:
        _fill_rows_sheet(ws, data, subsidy_name)

    # --- Лист 2: Не привязаны -----------------------------------------
    ws2 = wb.create_sheet("Не привязаны")
    ws2.sheet_view.showGridLines = True
    headers2 = ["№ п/п", "Дата", "Получатель", "ИНН", "Сумма, ₽", "Статья", "Подсказки"]
    _header_row(ws2, 1, headers2)
    row_idx = 2
    for r in data.get("rows", []):
        if r.get("status") != "registry_only":
            continue
        hints = r.get("near_miss") or []
        hint_text = "; ".join(
            f"{h.get('registry_number') or h.get('purchase_id')} (Δ {h.get('delta'):+.2f} ₽, {h.get('reason')})"
            for h in hints
        ) or "—"
        ws2.cell(row=row_idx, column=1, value=r.get("payment_number") or "—")
        ws2.cell(row=row_idx, column=2, value=r.get("payment_date") or "—")
        ws2.cell(row=row_idx, column=3, value=r.get("payee_name") or "—")
        ws2.cell(row=row_idx, column=4, value=r.get("payee_inn") or "—")
        ws2.cell(row=row_idx, column=5, value=r.get("amount") or 0)
        ws2.cell(row=row_idx, column=6, value=r.get("expense_name") or r.get("expense_code") or "—")
        ws2.cell(row=row_idx, column=7, value=hint_text)
        for col_i in range(1, len(headers2) + 1):
            ws2.cell(row=row_idx, column=col_i).border = _THIN_BORDER
        row_idx += 1
    for col, width in enumerate([12, 12, 28, 14, 14, 20, 50], 1):
        ws2.column_dimensions[chr(64 + col)].width = width

    # --- Лист 3: Отмечено, не подтверждено выпиской ---------------------
    ws3 = wb.create_sheet("Отмечено, не подтверждено")
    ws3.sheet_view.showGridLines = True
    headers3 = ["Документ", "Дата", "Сумма, ₽", "Закупка"]
    _header_row(ws3, 1, headers3)
    row_idx = 2
    for r in data.get("rows", []):
        if r.get("status") != "declared_unconfirmed":
            continue
        purchases = r.get("purchases") or []
        registry = ", ".join(p.get("registry_number") or str(p.get("id")) for p in purchases) or "—"
        ws3.cell(row=row_idx, column=1, value=r.get("payment_number") or "—")
        ws3.cell(row=row_idx, column=2, value=r.get("payment_date") or "—")
        ws3.cell(row=row_idx, column=3, value=r.get("amount") or 0)
        ws3.cell(row=row_idx, column=4, value=registry)
        for col_i in range(1, len(headers3) + 1):
            ws3.cell(row=row_idx, column=col_i).border = _THIN_BORDER
        row_idx += 1
    for col, width in enumerate([18, 12, 14, 28], 1):
        ws3.column_dimensions[chr(64 + col)].width = width

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
