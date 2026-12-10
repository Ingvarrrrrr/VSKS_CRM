"""Post-render вставка таблицы чеков на место sentinel-маркеров.

Вынесено из templates.py (ПРАВИЛО №5: < 500 строк на модуль) и переэкспортируется
из app.services.documents.templates и app.routers.documents.
"""

from __future__ import annotations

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


def _insert_table_at_paragraph(para, table) -> None:
    """Переносит `table._tbl` на место `para._p` (в body или внутри ячейки `<w:tc>`)."""
    target_xml = para._p
    table_xml = table._tbl
    parent = target_xml.getparent()
    if parent is not None and parent.tag == qn("w:tc"):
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
            for c_idx in range(eff_cols):
                row.cells[c_idx].width = _Cm(eff_col_w)

        for idx, png_path in enumerate(png_paths):
            r, c = divmod(idx, eff_cols)
            cell = table.rows[r].cells[c]
            para = cell.paragraphs[0]
            for run in list(para.runs):
                run.text = ""
            para.add_run().add_picture(png_path, width=_Cm(eff_img_w))

        _insert_table_at_paragraph(target_para, table)

    return True
