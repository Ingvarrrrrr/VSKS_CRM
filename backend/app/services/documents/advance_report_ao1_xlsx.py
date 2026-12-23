"""Генератор Excel-выгрузки «Позиции (для 1С)» по авансовому отчёту (.xlsx) —
один чистый лист с плоской таблицей всех оставшихся позиций PurchaseItem для загрузки в 1С.
(Сам печатный бланк АО-1 формируется в Word по оригинальному шаблону: advance_report_ao1_docx.py.)
"""
from __future__ import annotations

from io import BytesIO
from typing import Any, Optional

from openpyxl import Workbook

from app.services.documents.advance_amount import item_amount, resolve_advance_items_total
from app.services.documents.advance_report_ao1_parts import populate_1c_sheet, round2


def build_advance_report_ao1_xlsx(
    p: Any,
    *,
    receipts: list[Any] | None = None,
    org_name: str = "",
    org_okpo: str = "",
    dept_name: str = "",
    director_pos: str = "",
    director_fio: str = "",
    chief_accountant_fio: str = "",
    accountable_fio: str = "",
    accountable_position: str = "",
    accountable_tab_number: str = "",
    event_names: Optional[dict[int, str]] = None,
    contractor_names: Optional[dict[int, str]] = None,
    contractor_inns: Optional[dict[int, str]] = None,
    feo_names: Optional[dict[int, str]] = None,
) -> BytesIO:
    """Генерирует книгу Excel с одним чистым листом «Позиции (для 1С)»."""
    del (
        org_name, org_okpo, dept_name, director_pos, director_fio,
        chief_accountant_fio, accountable_fio, accountable_position, accountable_tab_number,
    )
    items = list(getattr(p, "items", None) or [])
    receipt_list = list(receipts if receipts is not None else (getattr(p, "receipts", None) or []))
    adv_total = resolve_advance_items_total(p)
    total_spent = round2(adv_total if adv_total is not None else sum(item_amount(it) for it in items))

    wb = Workbook()
    ws = wb.active
    populate_1c_sheet(
        ws, p, items, receipt_list,
        event_names=event_names or {},
        contractor_names=contractor_names or {},
        contractor_inns=contractor_inns or {},
        feo_names=feo_names or {},
        total_spent=total_spent,
    )
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
