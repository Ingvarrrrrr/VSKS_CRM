"""Заполнение оригинального бланка АО-1 (ОКУД 0302001) в формате Word (.docx)
без изменения его дизайна, полей, шрифтов и таблиц.
"""
from __future__ import annotations

import copy
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt, Twips

from app.services.documents.advance_amount import item_amount, resolve_advance_items_total
from app.services.documents.advance_report_ao1_parts import (
    build_reverse_rows,
    round2,
    rub_kop,
)
from app.services.documents.formatting import _fio_to_initials, _fmt_date, _fmt_money, _rubles_to_words

TEMPLATE_PATH = Path(__file__).resolve().parents[3] / "templates" / "advance_report_ao1.docx"
_MAX_BUH_ROWS = 8
_REV_START_ROW = 7
_NATIVE_REV_ROWS = 24  # R07..R30 в таблице 4 (doc.tables[3])

_RU_MONTHS_GEN = {
    1: "января", 2: "февраля", 3: "марта", 4: "апреля",
    5: "мая", 6: "июня", 7: "июля", 8: "августа",
    9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
}
_PICT_TAGS = (qn("w:pict"), qn("w:drawing"))


def _is_drawing_run(run) -> bool:
    el = run._r
    return any(el.find(f".//{tag}") is not None for tag in _PICT_TAGS)


def _set_paragraph_text(
    p,
    text: str,
    *,
    align: Optional[WD_ALIGN_PARAGRAPH] = None,
    size_pt: Optional[float] = None,
    bold: Optional[bool] = None,
) -> None:
    if align is not None:
        p.alignment = align
    text_runs = [r for r in p.runs if not _is_drawing_run(r)]
    if text_runs:
        target = text_runs[0]
        target.text = text
        for extra in text_runs[1:]:
            extra.text = ""
    else:
        target = p.add_run(text)
    if not target.font.name:
        target.font.name = "Times New Roman"
    if size_pt is not None:
        target.font.size = Pt(size_pt)
    if bold is not None:
        target.font.bold = bold


def _set_cell_text(
    cell,
    text: str,
    *,
    align: Optional[WD_ALIGN_PARAGRAPH] = None,
    size_pt: Optional[float] = None,
    bold: Optional[bool] = None,
) -> None:
    """Записывает текст в первый абзац ячейки, сохраняя родное форматирование."""
    _set_paragraph_text(cell.paragraphs[0], text, align=align, size_pt=size_pt, bold=bold)


def _fmt_date_ru_quotes(raw_dt: Any) -> str:
    if not raw_dt:
        return "«____» _______________ 20   г."
    d = raw_dt.date() if isinstance(raw_dt, datetime) else raw_dt
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return raw_dt
    if isinstance(d, date):
        month = _RU_MONTHS_GEN.get(d.month, "")
        return f"«{d.day:02d}» {month} {d.year} г."
    return "«____» _______________ 20   г."


def _find_paragraph_by_prefix(doc: Document, prefix: str, fallback_idx: int):
    for p in doc.paragraphs:
        if p.text.lstrip().startswith(prefix):
            return p
    if 0 <= fallback_idx < len(doc.paragraphs):
        return doc.paragraphs[fallback_idx]
    return None


def _fill_org_header(cell, org_name: str) -> None:
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.tab_stops.add_tab_stop(Twips(8640), WD_TAB_ALIGNMENT.RIGHT)
    text_runs = [r for r in p.runs if not _is_drawing_run(r)]
    org_clean = (org_name or "").strip() or "Наименование организации"
    if len(text_runs) >= 2:
        text_runs[0].text = org_clean
        text_runs[0].font.name = text_runs[0].font.name or "Times New Roman"
        text_runs[0].font.size = Pt(9 if len(org_clean) > 75 else 10)
        for mid in text_runs[1:-1]:
            mid.text = ""
        text_runs[-1].text = "\tпо ОКПО "
    else:
        _set_cell_text(cell, f"{org_clean}\tпо ОКПО ", align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10)


def _fill_buh_table(t0, items: list[Any]) -> None:
    debit_groups: dict[str, float] = {}
    debit_keys: list[str] = []
    for it in items:
        d_acc = (getattr(it, "debit_account", None) or "").strip() or "Не указан"
        if d_acc not in debit_groups:
            debit_groups[d_acc] = 0.0
            debit_keys.append(d_acc)
        debit_groups[d_acc] = round2(debit_groups[d_acc] + item_amount(it))

    entries: list[tuple[str, str, float]] = [(d_acc, "71", debit_groups[d_acc]) for d_acc in debit_keys]
    if len(entries) > _MAX_BUH_ROWS:
        head = entries[: _MAX_BUH_ROWS - 1]
        tail_sum = round2(sum(amt for _, _, amt in entries[_MAX_BUH_ROWS - 1 :]))
        entries = head + [("Прочие", "71", tail_sum)]

    for idx, (d_acc, c_acc, amt) in enumerate(entries[:_MAX_BUH_ROWS]):
        ri = 20 + idx
        amt_str = _fmt_money(amt)
        _set_cell_text(t0.cell(ri, 7), d_acc, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(t0.cell(ri, 9), amt_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9)
        _set_cell_text(t0.cell(ri, 10), c_acc, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(t0.cell(ri, 12), amt_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9)


def _fill_reverse_table(
    t3,
    rev_rows: list[dict[str, Any]],
    total_spent: float,
) -> None:
    if len(rev_rows) > _NATIVE_REV_ROWS:
        template_tr = t3.rows[_REV_START_ROW + _NATIVE_REV_ROWS - 1]._tr
        total_tr = t3.rows[-1]._tr
        for _ in range(len(rev_rows) - _NATIVE_REV_ROWS):
            total_tr.addprevious(copy.deepcopy(template_tr))

    for idx, rr in enumerate(rev_rows):
        row = t3.rows[_REV_START_ROW + idx]
        _set_cell_text(row.cells[0], str(rr["num"]), align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(row.cells[1], rr["doc_date"], align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=8.5)
        _set_cell_text(row.cells[2], rr["doc_num"], align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(row.cells[4], rr["description"], align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=9)
        _set_cell_text(row.cells[5], _fmt_money(rr["amount_report"]), align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9)
        _set_cell_text(row.cells[7], _fmt_money(rr["amount_accepted"]), align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=8.5)
        _set_cell_text(row.cells[9], rr["debit_account"], align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)

    tot_row = t3.rows[-1]
    tot_str = _fmt_money(total_spent)
    _set_cell_text(tot_row.cells[5], tot_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9, bold=True)
    _set_cell_text(tot_row.cells[7], tot_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=8.5, bold=True)


def build_advance_report_ao1_docx(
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
) -> bytes:
    """Заполняет оригинальный бланк АО-1 (backend/templates/advance_report_ao1.docx) и возвращает bytes."""
    del contractor_inns, feo_names  # используются в 1С-листе Excel, на бланк АО-1 не выводятся
    doc = Document(str(TEMPLATE_PATH))
    items = list(getattr(p, "items", None) or [])
    receipt_list = list(receipts if receipts is not None else (getattr(p, "receipts", None) or []))

    adv_total = resolve_advance_items_total(p)
    total_spent = round2(adv_total if adv_total is not None else sum(item_amount(it) for it in items))
    advance_received = round2(float(getattr(p, "advance_amount", None) or 0.0))
    remainder = round2(max(0.0, advance_received - total_spent))
    overrun = round2(max(0.0, total_spent - advance_received))

    rub, kop = rub_kop(total_spent)
    rub_str = f"{rub:,}".replace(",", " ")
    words_str = _rubles_to_words(total_spent)

    raw_dt = getattr(p, "contract_date", None) or getattr(p, "procurement_planned_date", None)
    doc_num = str(getattr(p, "purchase_number", None) or getattr(p, "registry_number", None) or getattr(p, "id", ""))
    doc_date = _fmt_date(raw_dt)
    doc_date_ru = _fmt_date_ru_quotes(raw_dt)

    t0 = doc.tables[0]
    _fill_org_header(t0.cell(2, 0), org_name)
    _set_cell_text(t0.cell(2, 11), (org_okpo or "").strip(), align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=8)
    _set_cell_text(t0.cell(12, 0), f"Структурное подразделение  {(dept_name or '').strip() or '—'}", size_pt=10)

    p_utv = t0.cell(5, 4).paragraphs[0]
    p_utv.paragraph_format.left_indent = Twips(1985)
    _set_paragraph_text(p_utv, f"Отчет в сумме {words_str}", align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=9)
    _set_cell_text(t0.cell(6, 8), f"{rub_str} руб. {kop:02d} коп.", align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10)
    _set_paragraph_text(
        t0.cell(7, 8).paragraphs[0],
        f"               Руководитель  {(director_pos or '').strip() or '_________________________'}",
        size_pt=10,
    )
    dir_init = _fio_to_initials(director_fio) if director_fio else ""
    _set_cell_text(t0.cell(8, 8), f"               ________________ {dir_init or '________________'}", size_pt=10)

    _set_cell_text(t0.cell(7, 4), doc_num, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=10)
    _set_cell_text(t0.cell(7, 5), doc_date, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
    _set_cell_text(
        t0.cell(13, 0),
        f"Подотчетное лицо {(accountable_fio or '').strip() or '—'}     Табельный номер ",
        size_pt=10,
    )
    _set_cell_text(
        t0.cell(13, 13),
        (accountable_tab_number or "").strip(),
        align=WD_ALIGN_PARAGRAPH.CENTER,
        size_pt=10,
    )
    purpose = (getattr(p, "subject", None) or getattr(p, "item_name", None) or "").strip() or "Хозяйственные и прочие расходы"
    prof_line = f"Профессия (должность) {(accountable_position or '').strip() or '—'}   Назначение аванса {purpose}"
    _set_cell_text(t0.cell(15, 0), prof_line, size_pt=9 if len(prof_line) > 85 else 10)

    left_values = [
        (18, _fmt_money(0.0)),
        (19, _fmt_money(0.0)),
        (20, _fmt_money(advance_received)),
        (24, _fmt_money(advance_received)),
        (25, _fmt_money(total_spent)),
        (26, _fmt_money(remainder)),
        (27, _fmt_money(overrun)),
    ]
    for ri, val_str in left_values:
        _set_cell_text(t0.cell(ri, 3), val_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=10)

    _fill_buh_table(t0, items)

    p_app = _find_paragraph_by_prefix(doc, "Приложение", 2)
    if p_app is not None:
        _set_paragraph_text(p_app, f"Приложение {len(receipt_list)} документов на _______ листах.", size_pt=10)

    p_chk = _find_paragraph_by_prefix(doc, "Отчет проверен", 4)
    if p_chk is not None:
        _set_paragraph_text(
            p_chk,
            f" Отчет проверен. К утверждению в сумме {rub_str} руб. {kop:02d} коп. ({words_str})",
            align=WD_ALIGN_PARAGRAPH.LEFT,
            size_pt=10,
        )

    p_cb = _find_paragraph_by_prefix(doc, "Главный бухгалтер", 7)
    if p_cb is not None and len(p_cb.runs) >= 2:
        cb_init = _fio_to_initials(chief_accountant_fio) if chief_accountant_fio else ""
        p_cb.runs[1].text = f" ___________________________     {cb_init or '________________________________________________________'}"
        for extra in p_cb.runs[2:]:
            extra.text = ""

    p_rec1 = _find_paragraph_by_prefix(doc, "Расписка.", 14)
    if p_rec1 is not None:
        acc_str = (accountable_fio or "").strip() or "____________________"
        _set_paragraph_text(
            p_rec1,
            f"Расписка. Принят к проверке от {acc_str} авансовый отчет № {doc_num} от {doc_date_ru}",
            align=WD_ALIGN_PARAGRAPH.LEFT,
            size_pt=10,
        )

    p_rec2 = _find_paragraph_by_prefix(doc, "на сумму", 15)
    if p_rec2 is not None:
        _set_paragraph_text(
            p_rec2,
            f"                  на сумму {rub_str} руб. {kop:02d} коп., количество документов {len(receipt_list)} на ________ листах",
            align=WD_ALIGN_PARAGRAPH.LEFT,
            size_pt=10,
        )

    p_sign = _find_paragraph_by_prefix(doc, "Подотчетное лицо", 22)
    if p_sign is not None:
        acc_init = _fio_to_initials(accountable_fio) if accountable_fio else ""
        _set_paragraph_text(
            p_sign,
            f"Подотчетное лицо __________________________________     {acc_init or '______________________________________________'}",
            size_pt=11,
        )

    rev_rows = build_reverse_rows(items, receipt_list, p, event_names or {}, contractor_names or {})
    _fill_reverse_table(doc.tables[3], rev_rows, total_spent)

    from io import BytesIO

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
