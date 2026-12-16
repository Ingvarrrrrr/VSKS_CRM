"""Post-render вставка таблицы чеков на место sentinel-маркеров.

Вынесено из templates.py (ПРАВИЛО №5: < 500 строк на модуль) и переэкспортируется
из app.services.documents.templates и app.routers.documents.
"""

from __future__ import annotations

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm as _Cm

from .doc_types import RECEIPTS_LIST_MARKER, RECEIPTS_TABLE_MARKER


def _iter_all_paragraphs(container):
    """Обходит параграфы контейнера и рекурсивно всех таблиц внутри него."""
    for p in container.paragraphs:
        yield p
    for tbl in container.tables:
        for row in tbl.rows:
            seen_cells = set()
            for cell in row.cells:
                cid = id(cell._tc)
                if cid in seen_cells:
                    continue
                seen_cells.add(cid)
                yield from _iter_all_paragraphs(cell)


def _clear_marker_in_paragraph(para, marker: str) -> None:
    """Удаляет текст sentinel-маркера из параграфа (в т.ч. если разбит по ранам)."""
    cleared = False
    for r in para.runs:
        if marker in r.text:
            r.text = r.text.replace(marker, "")
            cleared = True
    if not cleared and marker in para.text:
        new_text = para.text.replace(marker, "")
        for idx, r in enumerate(para.runs):
            r.text = new_text if idx == 0 else ""


def _clear_paragraph_to_empty(para) -> None:
    """Очищает содержимое <w:p>, оставляя сам <w:p> (и его <w:pPr>) валидным."""
    p_el = para._p
    w_pPr = qn("w:pPr")
    for child in list(p_el):
        if child.tag != w_pPr:
            p_el.remove(child)


def _set_row_cant_split(row) -> None:
    """Запрещает Word разрывать отдельную строку таблицы чеков пополам между страницами."""
    tr = row._tr
    trPr = tr.find(qn("w:trPr"))
    if trPr is None:
        trPr = OxmlElement("w:trPr")
        tr.insert(0, trPr)
    if trPr.find(qn("w:cantSplit")) is None:
        trPr.append(OxmlElement("w:cantSplit"))


def _is_container_only_table(tbl_el, marker: str) -> bool:
    """True, если таблица лежит прямо в <w:body> и не содержит ничего, кроме одного маркера."""
    tbl_parent = tbl_el.getparent()
    if tbl_parent is None or tbl_parent.tag != qn("w:body"):
        return False
    if (
        tbl_el.find(".//" + qn("w:tbl")) is not None
        or tbl_el.find(".//" + qn("w:drawing")) is not None
        or tbl_el.find(".//" + qn("w:pict")) is not None
        or tbl_el.find(".//" + qn("w:object")) is not None
    ):
        return False
    full_text = "".join(t.text or "" for t in tbl_el.iter(qn("w:t")))
    return full_text.replace(marker, "", 1).strip() == ""


def _strip_row_cant_split_and_floating(tc_el) -> None:
    """Снимает w:cantSplit со строки и w:tblpPr с внешней таблицы для переноса на следующие страницы."""
    cur = tc_el.getparent()
    while cur is not None and cur.tag != qn("w:body"):
        if cur.tag == qn("w:tr"):
            trPr = cur.find(qn("w:trPr"))
            if trPr is not None:
                for cs in trPr.findall(qn("w:cantSplit")):
                    trPr.remove(cs)
        elif cur.tag == qn("w:tbl"):
            tblPr = cur.find(qn("w:tblPr"))
            if tblPr is not None:
                for tp in tblPr.findall(qn("w:tblpPr")):
                    tblPr.remove(tp)
        cur = cur.getparent()


def _insert_table_at_paragraph(para, table, marker: str = "") -> None:
    """Переносит `table._tbl` на место `para._p` (в body или внутри ячейки `<w:tc>`)."""
    target_xml = para._p
    table_xml = table._tbl
    parent = target_xml.getparent()
    if parent is not None and parent.tag == qn("w:tc"):
        tr_el = parent.getparent()
        outer_tbl = tr_el.getparent() if tr_el is not None and tr_el.tag == qn("w:tr") else None
        if (
            outer_tbl is not None
            and outer_tbl.tag == qn("w:tbl")
            and marker
            and _is_container_only_table(outer_tbl, marker)
        ):
            outer_tbl.addprevious(table_xml)
            outer_tbl.getparent().remove(outer_tbl)
            return

        _strip_row_cant_split_and_floating(parent)
        # В OOXML ячейка <w:tc> обязана содержать хотя бы один <w:p> после <w:tbl>.
        target_xml.addprevious(table_xml)
        w_p = qn("w:p")
        has_following_p = any(el.tag == w_p for el in target_xml.itersiblings())
        if has_following_p:
            parent.remove(target_xml)
        else:
            _clear_paragraph_to_empty(para)
    else:
        target_xml.addnext(table_xml)
        if parent is not None:
            parent.remove(target_xml)


def _insert_receipts_table_if_marker(
    doc,
    png_paths: list,
    *,
    cols: int = 2,
    col_width_cm: float = 8.0,
    img_width_cm: float = 7.5,
) -> bool:
    """Находит параграфы с RECEIPTS_TABLE_MARKER или RECEIPTS_LIST_MARKER
    (в теле документа или внутри ячеек таблиц) и заменяет на реальную
    docx-таблицу с PNG чеков.

    - RECEIPTS_TABLE_MARKER → таблица 2 колонки (cols/col_width_cm/img_width_cm).
    - RECEIPTS_LIST_MARKER  → таблица 1 колонка (cols=1, col_width_cm=15.0, img_width_cm=10.0).
    """
    matches: list[tuple[object, str]] = []
    for p in _iter_all_paragraphs(doc):
        txt = p.text
        if RECEIPTS_TABLE_MARKER in txt:
            matches.append((p, RECEIPTS_TABLE_MARKER))
        elif RECEIPTS_LIST_MARKER in txt:
            matches.append((p, RECEIPTS_LIST_MARKER))

    if not matches:
        return False

    if not png_paths:
        for target_para, marker in matches:
            _clear_marker_in_paragraph(target_para, marker)
        return False

    for target_para, marker in matches:
        if marker == RECEIPTS_LIST_MARKER:
            eff_cols, eff_col_w, eff_img_w = 1, 15.0, 10.0
        else:
            eff_cols, eff_col_w, eff_img_w = cols, col_width_cm, img_width_cm

        rows = (len(png_paths) + eff_cols - 1) // eff_cols
        table = doc.add_table(rows=rows, cols=eff_cols)
        table.autofit = False
        for row in table.rows:
            _set_row_cant_split(row)
            for c_idx in range(eff_cols):
                row.cells[c_idx].width = _Cm(eff_col_w)

        for idx, png_path in enumerate(png_paths):
            r, c = divmod(idx, eff_cols)
            cell = table.rows[r].cells[c]
            para = cell.paragraphs[0]
            for run in list(para.runs):
                run.text = ""
            para.add_run().add_picture(png_path, width=_Cm(eff_img_w))

        _insert_table_at_paragraph(target_para, table, marker=marker)

    return True
