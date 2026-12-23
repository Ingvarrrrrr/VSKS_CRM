"""Генератор унифицированной формы АО-1 (ОКУД 0302001) в Excel (.xlsx) с двумя листами:
1. «АО-1» — лицевая сторона, расчёт аванса, «Бухгалтерская запись» (свод по дебету счетов),
   подписи, линия отреза, Расписка и Оборотная сторона (графы 1..9 ПО ЧЕКАМ).
2. «Позиции (для 1С)» — плоская таблица по каждой оставшейся PurchaseItem.
"""
from __future__ import annotations

from io import BytesIO
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.worksheet.pagebreak import Break

from app.services.documents.advance_amount import item_amount, resolve_advance_items_total
from app.services.documents.advance_report_ao1_parts import (
    AO1_BORDER,
    FONT_BOLD,
    FONT_REG,
    FONT_SMALL,
    FONT_TITLE,
    HEADER_FILL,
    TOTAL_FILL,
    build_reverse_rows,
    fmt_rub_kop_str,
    populate_1c_sheet,
    round2,
    style_range,
)
from app.services.documents.formatting import _fio_to_initials, _fmt_date, _rubles_to_words


FIXED_BUH_DATA_ROWS = 7
MIN_REVERSE_ROWS = 22


def _populate_ao1_sheet(
    ws,
    p: Any,
    items: list[Any],
    receipts: list[Any],
    *,
    org_name: str,
    org_okpo: str,
    dept_name: str,
    director_pos: str,
    director_fio: str,
    chief_accountant_fio: str,
    accountable_fio: str,
    accountable_position: str,
    accountable_tab_number: str,
    event_names: dict[int, str],
    contractor_names: dict[int, str],
) -> float:
    ws.title = "АО-1"
    ws.sheet_view.showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 2
    ws.page_margins.left = 0.4
    ws.page_margins.right = 0.4
    ws.page_margins.top = 0.4
    ws.page_margins.bottom = 0.4
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2

    widths = {1: 7, 2: 11, 3: 11, 4: 34, 5: 13, 6: 9, 7: 13, 8: 9, 9: 11}
    for col_idx, width in widths.items():
        ws.column_dimensions[ws.cell(1, col_idx).column_letter].width = width

    adv_total = resolve_advance_items_total(p)
    total_spent = round2(adv_total if adv_total is not None else sum(item_amount(it) for it in items))
    advance_received = round2(float(getattr(p, "advance_amount", None) or 0.0))
    remainder = round2(max(0.0, advance_received - total_spent))
    overrun = round2(max(0.0, total_spent - advance_received))

    doc_num = str(getattr(p, "purchase_number", None) or getattr(p, "registry_number", None) or getattr(p, "id", ""))
    doc_date = _fmt_date(getattr(p, "contract_date", None) or getattr(p, "procurement_planned_date", None))

    ws.merge_cells("F1:I1")
    ws["F1"] = "Унифицированная форма № АО-1\nУтверждена постановлением Госкомстата России от 01.08.2001 № 55"
    ws["F1"].font = FONT_SMALL
    ws["F1"].alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 24

    ws.merge_cells("G2:H2")
    ws["G2"] = "Код"
    ws["I2"] = ""
    ws.merge_cells("G3:H3")
    ws["G3"] = "Форма по ОКУД"
    ws["I3"] = "0302001"
    ws.merge_cells("G4:H4")
    ws["G4"] = "по ОКПО"
    ws["I4"] = org_okpo or ""
    style_range(ws, 2, 4, 7, 9, font=FONT_SMALL, border=AO1_BORDER, alignment=Alignment(horizontal="center", vertical="center"))

    org_text = (org_name or "").strip() or "Наименование организации"
    ws.merge_cells("A3:F3")
    ws["A3"] = org_text
    ws["A3"].font = FONT_BOLD
    ws["A3"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    org_len = len(org_text)
    if org_len > 110:
        ws.row_dimensions[3].height = max(44, ((org_len // 55) + 1) * 14)
    elif org_len > 60:
        ws.row_dimensions[3].height = 32
    else:
        ws.row_dimensions[3].height = 20

    ws.merge_cells("A4:F4")
    ws["A4"] = f"Структурное подразделение: {dept_name or '—'}"
    ws["A4"].font = FONT_REG
    ws["A4"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[4].height = 18

    ws.merge_cells("F5:I5")
    ws["F5"] = "УТВЕРЖДАЮ"
    ws["F5"].font = FONT_BOLD
    ws["F5"].alignment = Alignment(horizontal="center")

    ws.merge_cells("F6:I6")
    ws["F6"] = f"Отчет в сумме {fmt_rub_kop_str(total_spent)}"
    ws["F6"].font = FONT_REG
    ws["F6"].alignment = Alignment(wrap_text=True)

    ws.merge_cells("F7:I7")
    words_txt = f"({_rubles_to_words(total_spent)})"
    ws["F7"] = words_txt
    ws["F7"].font = FONT_SMALL
    ws["F7"].alignment = Alignment(wrap_text=True, vertical="center")
    if len(words_txt) > 45:
        ws.row_dimensions[7].height = 26

    ws.merge_cells("F8:I8")
    ws["F8"] = f"{director_pos or 'Руководитель'} ____________ / {_fio_to_initials(director_fio) if director_fio else '____________'}"
    ws["F8"].font = FONT_REG
    ws["F8"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[8].height = 22

    ws.merge_cells("A6:D6")
    ws["A6"] = f"АВАНСОВЫЙ ОТЧЕТ № {doc_num}" + (f" от {doc_date}" if doc_date else "")
    ws["A6"].font = FONT_TITLE
    ws["A6"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A7:E7")
    tab_part = f" (таб. № {accountable_tab_number})" if accountable_tab_number else ""
    ws["A7"] = f"Подотчетное лицо: {accountable_fio or '—'}{tab_part}"
    ws["A7"].font = FONT_REG

    ws.merge_cells("A8:E8")
    ws["A8"] = f"Профессия (должность): {accountable_position or '—'}"
    ws["A8"].font = FONT_REG

    ws.merge_cells("A9:I9")
    purpose = (getattr(p, "subject", None) or getattr(p, "item_name", None) or "").strip() or "Хозяйственные и прочие расходы"
    ws["A9"] = f"Назначение аванса: {purpose}"
    ws["A9"].font = FONT_REG
    ws["A9"].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    if len(purpose) > 95:
        ws.row_dimensions[9].height = 28

    r_tbl = 11
    ws.merge_cells(start_row=r_tbl, start_column=1, end_row=r_tbl, end_column=3)
    ws.cell(r_tbl, 1, "Наименование показателя")
    ws.cell(r_tbl, 4, "Сумма, руб. коп.")
    ws.cell(r_tbl, 6, "Дебет (счет, субсчет)")
    ws.cell(r_tbl, 7, "Кредит (счет, субсчет)")
    ws.merge_cells(start_row=r_tbl, start_column=8, end_row=r_tbl, end_column=9)
    ws.cell(r_tbl, 8, "Бухгалтерская запись: Сумма, руб. коп.")
    style_range(ws, r_tbl, r_tbl, 1, 4, font=FONT_BOLD, border=AO1_BORDER, fill=HEADER_FILL, alignment=Alignment(horizontal="center", vertical="center", wrap_text=True))
    style_range(ws, r_tbl, r_tbl, 6, 9, font=FONT_BOLD, border=AO1_BORDER, fill=HEADER_FILL, alignment=Alignment(horizontal="center", vertical="center", wrap_text=True))
    ws.row_dimensions[r_tbl].height = 24

    left_rows: list[tuple[str, float | str]] = [
        ("Предыдущий аванс: остаток", 0.0),
        ("Предыдущий аванс: перерасход", 0.0),
        ("Получен аванс: 1. из кассы", advance_received),
        ("1а. в валюте (справочно)", ""),
        ("Итого получено", advance_received),
        ("Израсходовано", total_spent),
        ("Остаток", remainder),
        ("Перерасход", overrun),
    ]

    debit_groups: dict[str, float] = {}
    debit_keys: list[str] = []
    for it in items:
        d_acc = (getattr(it, "debit_account", None) or "").strip() or "Не указан"
        if d_acc not in debit_groups:
            debit_groups[d_acc] = 0.0
            debit_keys.append(d_acc)
        debit_groups[d_acc] = round2(debit_groups[d_acc] + item_amount(it))

    buh_entries: list[tuple[str, str, float | str, bool]] = [
        (d_acc, "71", debit_groups[d_acc], False) for d_acc in debit_keys
    ]
    while len(buh_entries) < FIXED_BUH_DATA_ROWS:
        buh_entries.append(("", "", "", False))
    right_rows = buh_entries + [("Итого по бухгалтерской записи", "", total_spent, True)]

    n_side = max(len(left_rows), len(right_rows))
    for i in range(n_side):
        row_i = r_tbl + 1 + i
        ws.row_dimensions[row_i].height = 18
        if i < len(left_rows):
            lbl, val = left_rows[i]
            ws.merge_cells(start_row=row_i, start_column=1, end_row=row_i, end_column=3)
            ws.cell(row_i, 1, lbl)
            c_val = ws.cell(row_i, 4, val)
            if isinstance(val, (int, float)):
                c_val.number_format = "#,##0.00"
            is_emph = lbl in ("Израсходовано", "Итого получено")
            style_range(ws, row_i, row_i, 1, 4, font=FONT_BOLD if is_emph else FONT_REG, border=AO1_BORDER)
            c_val.alignment = Alignment(horizontal="right", vertical="center")

        if i < len(right_rows):
            d_code, c_code, amt, is_tot = right_rows[i]
            if is_tot:
                ws.merge_cells(start_row=row_i, start_column=6, end_row=row_i, end_column=7)
                ws.cell(row_i, 6, d_code)
            else:
                ws.cell(row_i, 6, d_code).alignment = Alignment(horizontal="center", vertical="center")
                ws.cell(row_i, 7, c_code).alignment = Alignment(horizontal="center", vertical="center")
            ws.merge_cells(start_row=row_i, start_column=8, end_row=row_i, end_column=9)
            c_amt = ws.cell(row_i, 8, amt)
            if isinstance(amt, (int, float)):
                c_amt.number_format = "#,##0.00"
            c_amt.alignment = Alignment(horizontal="right", vertical="center")
            style_range(
                ws, row_i, row_i, 6, 9,
                font=FONT_BOLD if is_tot else FONT_REG,
                border=AO1_BORDER,
                fill=TOTAL_FILL if is_tot else None,
            )

    r_cur = r_tbl + 1 + n_side + 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    ws.cell(r_cur, 1, f"Приложение: {len(receipts)} документов на ____ листах.").font = FONT_REG
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    checked_txt = f"Отчет проверен. К утверждению в сумме {fmt_rub_kop_str(total_spent)} ({_rubles_to_words(total_spent)})"
    ws.cell(r_cur, 1, checked_txt).font = FONT_BOLD
    ws.cell(r_cur, 1).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[r_cur].height = 24 if len(checked_txt) > 90 else 18
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=5)
    ws.cell(r_cur, 1, f"Главный бухгалтер ____________ / {_fio_to_initials(chief_accountant_fio) if chief_accountant_fio else '____________'}").font = FONT_REG
    ws.merge_cells(start_row=r_cur, start_column=6, end_row=r_cur, end_column=9)
    ws.cell(r_cur, 6, "Бухгалтер ____________ / ____________").font = FONT_REG
    ws.row_dimensions[r_cur].height = 20
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    ws.cell(r_cur, 1, "Остаток внесен / Перерасход выдан в сумме ______ руб. __ коп. по кассовому ордеру № ____ от «__» ______ 20__ г.").font = FONT_SMALL
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    ws.cell(r_cur, 1, "Бухгалтер (кассир) ____________ / ____________   «___» __________ 20__ г.").font = FONT_SMALL
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    c_cut = ws.cell(r_cur, 1, "- - - - - - - - - - - - - - - - - - - - линия отреза - - - - - - - - - - - - - - - - - - - -")
    c_cut.font = FONT_SMALL
    c_cut.alignment = Alignment(horizontal="center")
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    ws.cell(
        r_cur, 1,
        f"Расписка. Принят к проверке от {accountable_fio or '____________'} авансовый отчет № {doc_num}"
        + (f" от {doc_date}" if doc_date else "")
        + f" на сумму {fmt_rub_kop_str(total_spent)}, количество документов {len(receipts)} на ____ листах. Бухгалтер ____________ «___» __________ 20__ г.",
    )
    style_range(
        ws, r_cur, r_cur, 1, 9,
        font=FONT_REG,
        border=AO1_BORDER,
        alignment=Alignment(horizontal="left", vertical="center", wrap_text=True),
    )
    ws.row_dimensions[r_cur].height = 32

    ws.row_breaks.append(Break(id=r_cur))
    r_cur += 1
    ws.merge_cells(start_row=r_cur, start_column=1, end_row=r_cur, end_column=9)
    ws.cell(r_cur, 1, "Оборотная сторона формы № АО-1").font = FONT_BOLD
    ws.cell(r_cur, 1).alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[r_cur].height = 20

    r_hdr1, r_hdr2, r_num_hdr = r_cur + 1, r_cur + 2, r_cur + 3
    ws.merge_cells(start_row=r_hdr1, start_column=1, end_row=r_hdr2, end_column=1)
    ws.cell(r_hdr1, 1, "Номер\nпо порядку")
    ws.merge_cells(start_row=r_hdr1, start_column=2, end_row=r_hdr1, end_column=4)
    ws.cell(r_hdr1, 2, "Документ, подтверждающий произведенные расходы")
    ws.cell(r_hdr2, 2, "дата")
    ws.cell(r_hdr2, 3, "номер")
    ws.cell(r_hdr2, 4, "наименование документа (расхода)")
    ws.merge_cells(start_row=r_hdr1, start_column=5, end_row=r_hdr1, end_column=6)
    ws.cell(r_hdr1, 5, "Сумма расхода по отчету")
    ws.cell(r_hdr2, 5, "в руб. коп.")
    ws.cell(r_hdr2, 6, "в валюте")
    ws.merge_cells(start_row=r_hdr1, start_column=7, end_row=r_hdr1, end_column=8)
    ws.cell(r_hdr1, 7, "Сумма расхода, принятая к учету")
    ws.cell(r_hdr2, 7, "в руб. коп.")
    ws.cell(r_hdr2, 8, "в валюте")
    ws.merge_cells(start_row=r_hdr1, start_column=9, end_row=r_hdr2, end_column=9)
    ws.cell(r_hdr1, 9, "Дебет счета,\nсубсчета")
    for col_i in range(1, 10):
        ws.cell(r_num_hdr, col_i, col_i)

    style_range(
        ws, r_hdr1, r_num_hdr, 1, 9,
        font=FONT_BOLD, border=AO1_BORDER, fill=HEADER_FILL,
        alignment=Alignment(horizontal="center", vertical="center", wrap_text=True),
    )
    ws.row_dimensions[r_hdr1].height = 24
    ws.row_dimensions[r_hdr2].height = 22
    ws.row_dimensions[r_num_hdr].height = 16

    rev_rows = build_reverse_rows(items, receipts, p, event_names, contractor_names)
    total_rev_rows = max(MIN_REVERSE_ROWS, len(rev_rows))
    r_data = r_num_hdr + 1
    for idx in range(total_rev_rows):
        if idx < len(rev_rows):
            rr = rev_rows[idx]
            ws.cell(r_data, 1, rr["num"])
            ws.cell(r_data, 2, rr["doc_date"])
            ws.cell(r_data, 3, rr["doc_num"])
            ws.cell(r_data, 4, rr["description"])
            c5 = ws.cell(r_data, 5, rr["amount_report"])
            ws.cell(r_data, 6, "")
            c7 = ws.cell(r_data, 7, rr["amount_accepted"])
            ws.cell(r_data, 8, "")
            ws.cell(r_data, 9, rr["debit_account"])
            style_range(ws, r_data, r_data, 1, 9, font=FONT_REG, border=AO1_BORDER)
            for ci in (1, 2, 3, 9):
                ws.cell(r_data, ci).alignment = Alignment(horizontal="center", vertical="center")
            ws.cell(r_data, 4).alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            c5.number_format = "#,##0.00"
            c5.alignment = Alignment(horizontal="right", vertical="center")
            c7.number_format = "#,##0.00"
            c7.alignment = Alignment(horizontal="right", vertical="center")
            desc_len = len(rr["description"] or "")
            ws.row_dimensions[r_data].height = max(20, 28 if desc_len > 42 else 20)
        else:
            for ci in range(1, 10):
                ws.cell(r_data, ci, "")
            style_range(ws, r_data, r_data, 1, 9, font=FONT_REG, border=AO1_BORDER)
            ws.row_dimensions[r_data].height = 20
        r_data += 1

    ws.merge_cells(start_row=r_data, start_column=1, end_row=r_data, end_column=4)
    ws.cell(r_data, 1, "Итого")
    c_tot5 = ws.cell(r_data, 5, total_spent)
    c_tot7 = ws.cell(r_data, 7, total_spent)
    style_range(ws, r_data, r_data, 1, 9, font=FONT_BOLD, border=AO1_BORDER, fill=TOTAL_FILL)
    ws.cell(r_data, 1).alignment = Alignment(horizontal="right", vertical="center")
    c_tot5.number_format = "#,##0.00"
    c_tot5.alignment = Alignment(horizontal="right", vertical="center")
    c_tot7.number_format = "#,##0.00"
    c_tot7.alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[r_data].height = 20

    r_sign = r_data + 2
    ws.merge_cells(start_row=r_sign, start_column=1, end_row=r_sign, end_column=9)
    ws.cell(r_sign, 1, f"Подотчетное лицо ____________ / {_fio_to_initials(accountable_fio) if accountable_fio else '____________'}   «___» __________ 20__ г.").font = FONT_REG
    return total_spent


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
    """Генерирует книгу Excel с двумя листами («АО-1» и «Позиции (для 1С)»)."""
    items = list(getattr(p, "items", None) or [])
    receipt_list = list(receipts if receipts is not None else (getattr(p, "receipts", None) or []))
    wb = Workbook()
    ws1 = wb.active
    total_spent = _populate_ao1_sheet(
        ws1, p, items, receipt_list,
        org_name=org_name,
        org_okpo=org_okpo,
        dept_name=dept_name,
        director_pos=director_pos,
        director_fio=director_fio,
        chief_accountant_fio=chief_accountant_fio,
        accountable_fio=accountable_fio,
        accountable_position=accountable_position,
        accountable_tab_number=accountable_tab_number,
        event_names=event_names or {},
        contractor_names=contractor_names or {},
    )
    ws2 = wb.create_sheet(title="Позиции (для 1С)")
    populate_1c_sheet(
        ws2, p, items, receipt_list,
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
