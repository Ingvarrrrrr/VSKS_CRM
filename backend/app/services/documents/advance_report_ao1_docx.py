"""Заполнение оригинального бланка АО-1 (ОКУД 0302001) в формате Word (.docx)
без изменения его дизайна, полей, шрифтов и таблиц.
"""
from __future__ import annotations

import copy
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml.ns import qn
from docx.shared import Pt, Twips

from app.services.documents.advance_amount import item_amount, resolve_advance_items_total
from app.services.documents.advance_report_ao1_parts import (
    abbreviate_org_name,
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
    p, text: str, *, align: Optional[WD_ALIGN_PARAGRAPH] = None, size_pt: Optional[float] = None, bold: Optional[bool] = None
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
    cell, text: str, *, align: Optional[WD_ALIGN_PARAGRAPH] = None, size_pt: Optional[float] = None, bold: Optional[bool] = None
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


def _set_mixed_runs(
    p, parts: list[tuple[str, bool]], *, align: Optional[WD_ALIGN_PARAGRAPH] = None, size_pt: Optional[float] = None
) -> None:
    """Записывает в абзац фрагменты `(текст, underline)`, очищая лишние старые run'ы."""
    if align is not None:
        p.alignment = align
    text_runs = [r for r in p.runs if not _is_drawing_run(r)]
    for idx, (text, is_underlined) in enumerate(parts):
        run = text_runs[idx] if idx < len(text_runs) else p.add_run("")
        run.text = text
        if not run.font.name:
            run.font.name = "Times New Roman"
        if size_pt is not None:
            run.font.size = Pt(size_pt)
        run.underline = is_underlined
    for extra in text_runs[len(parts) :]:
        extra.text = ""


def _compact_org_name(org_name: str) -> str:
    """Сокращает длинное название организации (> 80 символов), чтобы оно поместилось в 1 строку."""
    s = " ".join((org_name or "").strip().split())
    if not s:
        return "Наименование организации"
    if len(s) <= 80:
        return s
    s = abbreviate_org_name(s)
    if len(s) <= 80:
        return s
    for q_char in ("«", '"', "„"):
        q_idx = s.find(q_char)
        if q_idx > 0:
            prefix = s[:q_idx].strip()
            words = [w for w in prefix.split() if w]
            if len(words) >= 2:
                acronym = "".join(
                    next((ch.upper() for ch in w if ch.isalpha()), "") for w in words
                )
                if acronym:
                    candidate = f"{acronym} {s[q_idx:].lstrip()}"
                    if len(candidate) < len(s):
                        s = candidate
                    break
    return s


def _estimate_text_pt(text: str, size_pt: float) -> float:
    """Консервативно оценивает ширину строки Times New Roman в пунктах."""
    total = 0.0
    for ch in text:
        if ch in (" ", "\u00A0"):
            total += 0.25
        elif ch.isupper():
            total += 0.70
        elif ch in ".,:;!|ilI1()«»\"'":
            total += 0.34
        elif ch in "жЖмМшШщЩюЮфФ":
            total += 0.68
        else:
            total += 0.50
    return total * size_pt


def _pad_field_nbsp(
    text: str, size_pt: float, target_pt: float, *, center: bool = False, left_pt: Optional[float] = None
) -> str:
    """Добивает строку неразрывными пробелами до фиксированной ширины графы (pt)."""
    cur = _estimate_text_pt(text, size_pt)
    if cur >= target_pt:
        return text
    nbsp_pt = 0.25 * size_pt
    n = int((target_pt - cur) / nbsp_pt)
    if n <= 0:
        return text
    if left_pt is not None:
        left = max(0, min(n, int(left_pt / nbsp_pt)))
        return ("\u00A0" * left) + text + ("\u00A0" * (n - left))
    if center:
        left = n // 2
        return ("\u00A0" * left) + text + ("\u00A0" * (n - left))
    return text + ("\u00A0" * n)


def _fill_org_header(cell, org_name: str) -> None:
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.tab_stops.clear_all()
    p.paragraph_format.tab_stops.add_tab_stop(Twips(8680), WD_TAB_ALIGNMENT.RIGHT)
    for r in list(p.runs):
        if _is_drawing_run(r):
            p._p.remove(r._r)

    org_clean = _compact_org_name(org_name)
    org_size = 7.0 if len(org_clean) > 65 else (7.5 if len(org_clean) > 45 else 8.5)
    while org_size > 6.5 and _estimate_text_pt(org_clean, org_size) > 350.0:
        org_size = round(org_size - 0.5, 1)

    org_field = _pad_field_nbsp(org_clean, org_size, 350.0)
    _set_mixed_runs(p, [(org_field, True), ("\tпо ОКПО ", False)], align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=org_size)
    okpo_runs = [r for r in p.runs if "по ОКПО" in r.text]
    if okpo_runs:
        okpo_runs[-1].font.size = Pt(8.5)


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
        row_cells = t0.rows[20 + idx].cells
        amt_str = _fmt_money(amt)
        _set_cell_text(row_cells[7], d_acc, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(row_cells[9], amt_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9)
        _set_cell_text(row_cells[10], c_acc, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)
        _set_cell_text(row_cells[12], amt_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=9)


def _fill_reverse_table(t3, rev_rows: list[dict[str, Any]], total_spent: float) -> None:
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


def _fill_utv_block(
    t0, words_str: str, rub_str: str, kop: int, doc_num: str, doc_date: str, director_pos: str, director_fio: str
) -> None:
    p_utv = t0.rows[5].cells[4].paragraphs[0]
    p_utv.paragraph_format.left_indent = Twips(2165)
    utv_len = len("Отчет в сумме ") + len(words_str)
    utv_sz = 6.0 if utv_len > 85 else (6.5 if utv_len > 65 else (7.0 if utv_len > 45 else 8.5))
    while utv_sz > 6.0 and _estimate_text_pt("Отчет в сумме " + words_str, utv_sz) > 231.0:
        utv_sz = round(utv_sz - 0.5, 1)
    _set_mixed_runs(p_utv, [("Отчет в сумме ", False), (words_str, True)], align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=utv_sz)

    p_sum = t0.rows[6].cells[8].paragraphs[0]
    p_sum.paragraph_format.left_indent = Twips(180)
    rub_field = _pad_field_nbsp(rub_str, 10.0, 125.0, center=True)
    kop_field = _pad_field_nbsp(f"{kop:02d}", 10.0, 22.0, center=True)
    _set_mixed_runs(
        p_sum,
        [(rub_field, True), (" руб. ", False), (kop_field, True), (" коп.", False)],
        align=WD_ALIGN_PARAGRAPH.LEFT,
        size_pt=10,
    )
    _set_cell_text(t0.rows[7].cells[4], doc_num, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9 if len(doc_num) > 5 else 10)
    _set_cell_text(t0.rows[7].cells[5], doc_date, align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=9)

    dir_pos_clean = (director_pos or "").strip()
    p_dir_pos = t0.rows[7].cells[8].paragraphs[0]
    p_dir_pos.paragraph_format.left_indent = Twips(180)
    p_dir_pos.paragraph_format.tab_stops.clear_all()
    p_dir_pos.paragraph_format.tab_stops.add_tab_stop(Twips(2830), WD_TAB_ALIGNMENT.CENTER)
    dir_pos_sz = 8.5 if len(dir_pos_clean) > 22 else (9.0 if len(dir_pos_clean) > 14 else 10.0)
    while dir_pos_sz > 7.5 and _estimate_text_pt(dir_pos_clean, dir_pos_sz) > 130.0:
        dir_pos_sz = round(dir_pos_sz - 0.5, 1)
    dir_pos_parts = (
        [("Руководитель ", False), ("\t", False), (_pad_field_nbsp(dir_pos_clean, dir_pos_sz, 110.0, center=True), True)]
        if dir_pos_clean
        else [("Руководитель ", False), ("\t", False), ("_________________________", False)]
    )
    _set_mixed_runs(p_dir_pos, dir_pos_parts, align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=dir_pos_sz)

    dir_init = _fio_to_initials(director_fio) if director_fio else ""
    p_dir_sig = t0.rows[8].cells[8].paragraphs[0]
    p_dir_sig.paragraph_format.left_indent = Twips(180)
    p_dir_sig.paragraph_format.tab_stops.clear_all()
    p_dir_sig.paragraph_format.tab_stops.add_tab_stop(Twips(1657), WD_TAB_ALIGNMENT.CENTER)
    p_dir_sig.paragraph_format.tab_stops.add_tab_stop(Twips(3950), WD_TAB_ALIGNMENT.CENTER)
    dir_init_sz = 9.0 if len(dir_init) > 16 else 10.0
    sig_fio_field = _pad_field_nbsp(dir_init, dir_init_sz, 74.0, center=True) if dir_init else "________________"
    _set_mixed_runs(
        p_dir_sig,
        [("\t", False), ("________________", False), ("\t", False), (sig_fio_field, bool(dir_init))],
        align=WD_ALIGN_PARAGRAPH.LEFT,
        size_pt=dir_init_sz,
    )


def _fill_accountable_header(t0, dept_name: str, accountable_fio: str, accountable_position: str, accountable_tab_number: str, purpose_raw: str) -> None:
    dept_val = (dept_name or "").strip() or "—"
    dept_sz = 8.5 if len(dept_val) > 65 else (9.0 if len(dept_val) > 50 else 10.0)
    dept_field = _pad_field_nbsp(dept_val, dept_sz, 466.0 - _estimate_text_pt("Структурное подразделение ", dept_sz))
    _set_mixed_runs(t0.rows[12].cells[0].paragraphs[0], [("Структурное подразделение ", False), (dept_field, True)], align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=dept_sz)

    acc_fio_val = (accountable_fio or "").strip() or "—"
    p_acc = t0.rows[13].cells[0].paragraphs[0]
    p_acc.paragraph_format.tab_stops.clear_all()
    p_acc.paragraph_format.tab_stops.add_tab_stop(Twips(9350), WD_TAB_ALIGNMENT.RIGHT)
    acc_sz = 9.0 if len(acc_fio_val) > 45 else 10.0
    acc_lbl_l = _estimate_text_pt("Подотчетное лицо ", acc_sz)
    acc_target_pt = 467.5 - _estimate_text_pt("Табельный номер ", acc_sz) - 14.0 - acc_lbl_l
    acc_left_pt = max(6.0, 197.4 - acc_lbl_l - _estimate_text_pt(acc_fio_val, acc_sz) / 2.0)
    acc_field = _pad_field_nbsp(acc_fio_val, acc_sz, acc_target_pt, left_pt=acc_left_pt)
    _set_mixed_runs(p_acc, [("Подотчетное лицо ", False), (acc_field, True), ("\tТабельный номер ", False)], align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=acc_sz)
    _set_cell_text(t0.rows[13].cells[13], (accountable_tab_number or "").strip(), align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=10)

    pos_val = (accountable_position or "").strip() or "—"
    purpose = (purpose_raw or "").strip() or "Хозяйственные и прочие расходы"
    r15_sz = 6.0
    for cand_sz in (10.0, 9.0, 8.5, 8.0, 7.5, 7.0, 6.5, 6.0):
        r15_sz = cand_sz
        if (
            _estimate_text_pt("Профессия (должность) ", cand_sz)
            + _estimate_text_pt(pos_val, cand_sz)
            + _estimate_text_pt("   Назначение аванса ", cand_sz)
            + _estimate_text_pt(purpose, cand_sz)
        ) <= 496.0:
            break
    avail_pt = max(20.0, 514.0 - _estimate_text_pt("Профессия (должность) ", r15_sz) - _estimate_text_pt("   Назначение аванса ", r15_sz))
    pos_min = _estimate_text_pt(pos_val, r15_sz) + 6.0
    purp_min = _estimate_text_pt(purpose, r15_sz) + 6.0
    pos_target = max(pos_min, min(avail_pt * 0.42, avail_pt - purp_min))
    purp_target = max(purp_min, avail_pt - pos_target)
    _set_mixed_runs(
        t0.rows[15].cells[0].paragraphs[0],
        [
            ("Профессия (должность) ", False),
            (_pad_field_nbsp(pos_val, r15_sz, pos_target), True),
            ("   Назначение аванса ", False),
            (_pad_field_nbsp(purpose, r15_sz, purp_target), True),
        ],
        align=WD_ALIGN_PARAGRAPH.LEFT,
        size_pt=r15_sz,
    )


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
    # Важно: в doc.tables[0] строки имеют разное число merged-ячеек (11/13/14),
    # из-за чего python-docx `t0.cell(ri, ci)` сдвигается по плоскому массиву.
    # Всегда адресуем ячейки лицевой стороны строго через `t0.rows[ri].cells[ci]`.
    _fill_org_header(t0.rows[2].cells[0], org_name)
    _set_cell_text(t0.rows[2].cells[11], (org_okpo or "").strip(), align=WD_ALIGN_PARAGRAPH.CENTER, size_pt=8)
    _fill_utv_block(t0, words_str, rub_str, kop, doc_num, doc_date, director_pos, director_fio)

    p_app_dt = t0.rows[10].cells[0].paragraphs[0]
    p_app_dt.paragraph_format.left_indent = Twips(5671)
    _set_paragraph_text(p_app_dt, doc_date_ru, align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10)

    _fill_accountable_header(
        t0, dept_name, accountable_fio, accountable_position, accountable_tab_number,
        getattr(p, "subject", None) or getattr(p, "item_name", None) or "",
    )
    left_values = [
        (18, _fmt_money(0.0)), (19, _fmt_money(0.0)), (20, _fmt_money(advance_received)),
        (24, _fmt_money(advance_received)), (25, _fmt_money(total_spent)),
        (26, _fmt_money(remainder)), (27, _fmt_money(overrun)),
    ]
    for ri, val_str in left_values:
        _set_cell_text(t0.rows[ri].cells[3], val_str, align=WD_ALIGN_PARAGRAPH.RIGHT, size_pt=10)
    _fill_buh_table(t0, items)

    p_app = _find_paragraph_by_prefix(doc, "Приложение", 2)
    if p_app is not None:
        _set_paragraph_text(p_app, f"Приложение {len(receipt_list)} документов на _______ листах.", size_pt=10)

    p_chk = _find_paragraph_by_prefix(doc, "Отчет проверен", 4)
    if p_chk is not None:
        _set_paragraph_text(
            p_chk, f" Отчет проверен. К утверждению в сумме {rub_str} руб. {kop:02d} коп. ({words_str})",
            align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10,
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
            p_rec1, f"Расписка. Принят к проверке от {acc_str} авансовый отчет № {doc_num} от {doc_date_ru}",
            align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10,
        )

    p_rec2 = _find_paragraph_by_prefix(doc, "на сумму", 15)
    if p_rec2 is not None:
        _set_paragraph_text(
            p_rec2, f"                  на сумму {rub_str} руб. {kop:02d} коп., количество документов {len(receipt_list)} на ________ листах",
            align=WD_ALIGN_PARAGRAPH.LEFT, size_pt=10,
        )

    p_sign = _find_paragraph_by_prefix(doc, "Подотчетное лицо", 22)
    if p_sign is not None:
        acc_init = _fio_to_initials(accountable_fio) if accountable_fio else ""
        _set_paragraph_text(
            p_sign, f"Подотчетное лицо __________________________________     {acc_init or '______________________________________________'}",
            size_pt=11,
        )

    rev_rows = build_reverse_rows(items, receipt_list, p, event_names or {}, contractor_names or {})
    _fill_reverse_table(doc.tables[3], rev_rows, total_spent)

    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
