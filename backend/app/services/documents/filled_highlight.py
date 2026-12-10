"""Жёлтая подсветка автоматически заполненных значений при рендере .docx (ПРАВИЛО №6).

Механизм:
  1. При рендере через docxtpl передаётся Jinja2 Environment с `autoescape=True`
     и функцией `finalize`. В отличие от подмены значений в `context` на RichText,
     `finalize` вызывается ТОЛЬКО на этапе вывода `{{ expr }}`, поэтому все
     `{% if %}`, `{% for %}`, сравнения и фильтры работают на исходных данных.
  2. Непустые примитивные значения (str, int, float, Decimal — исключая bool,
     MarkupSafe Markup, Blank, InlineImage, RichText, Listing и т.п.)
     оборачиваются в невидимые маркеры Private Use Area: `\uE001...\uE002`.
  3. Пост-обработка OOXML (`highlight_filled_markers_in_doc`) проходит по
     `word/document.xml`, колонтитулам и сноскам, разрезает `<w:r>` (включая
     переносы `<w:br/>` и табуляции `<w:tab/>`) вокруг маркеров, добавляет
     `<w:highlight w:val="yellow"/>` и полностью удаляет `\uE001`/`\uE002`.
"""

from __future__ import annotations

import copy
import re
from decimal import Decimal
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from jinja2 import Environment
from lxml import etree
from markupsafe import Markup

from .doc_types import RECEIPTS_LIST_MARKER, RECEIPTS_TABLE_MARKER

FILL_START = "\uE001"
FILL_END = "\uE002"
_SENTINEL_MARKERS: frozenset[str] = frozenset({
    RECEIPTS_TABLE_MARKER,
    RECEIPTS_LIST_MARKER,
})
_FILL_SPLIT_RE = re.compile(f"({FILL_START}|{FILL_END})")
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# Порядок дочерних тегов <w:rPr> по спецификации OOXML (ECMA-376 CT_RPr)
_RPR_ORDER: tuple[str, ...] = (
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps",
    "strike", "dstrike", "outline", "shadow", "emboss", "imprint",
    "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing",
    "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect",
    "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang",
    "eastAsianLayout", "specVanish", "oMath", "rPrChange",
)
_RPR_RANK: dict[str, int] = {name: idx for idx, name in enumerate(_RPR_ORDER)}


def _local_tag(el) -> str:
    tag = el.tag
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def ensure_rpr(r_el):
    """Возвращает существующий <w:rPr> у <w:r> или создаёт новый в начале <w:r>."""
    rPr = r_el.find(qn("w:rPr"))
    if rPr is None:
        rPr = OxmlElement("w:rPr")
        r_el.insert(0, rPr)
    return rPr


def insert_rpr_child(rPr, new_el) -> None:
    """Вставляет дочерний элемент в <w:rPr> в корректном порядке OOXML,
    предварительно удаляя существующий элемент с тем же именем тега."""
    target_name = _local_tag(new_el)
    for old in list(rPr.findall(new_el.tag)):
        rPr.remove(old)
    target_rank = _RPR_RANK.get(target_name, len(_RPR_ORDER))
    for idx, child in enumerate(list(rPr)):
        if _RPR_RANK.get(_local_tag(child), len(_RPR_ORDER)) > target_rank:
            rPr.insert(idx, new_el)
            return
    rPr.append(new_el)


def set_yellow_highlight(r_el) -> None:
    """Добавляет или заменяет <w:highlight w:val="yellow"/> в <w:rPr> элемента <w:r>."""
    rPr = ensure_rpr(r_el)
    hl = OxmlElement("w:highlight")
    hl.set(qn("w:val"), "yellow")
    insert_rpr_child(rPr, hl)


def _finalize_filled(val: Any) -> Any:
    """Jinja2 finalize: оборачивает непустые автозаполненные значения в PUA-маркеры."""
    if val is None or isinstance(val, (bool, Markup)):
        return val
    # Blank, InlineImage, RichText, Listing, Subdoc, R, Undefined и т.п.
    if hasattr(val, "__html__"):
        return val
    if not isinstance(val, (str, int, float, Decimal)):
        return val
    text = str(val)
    if not text or not text.strip():
        return val
    if text in _SENTINEL_MARKERS:
        return val
    # Игнорируем чисто-пустографки без букв/цифр ("____", "__.__.____", "—")
    if not any(ch.isalnum() for ch in text):
        return val
    clean = text.replace(FILL_START, "").replace(FILL_END, "")
    if not clean or not clean.strip():
        return val
    return f"{FILL_START}{clean}{FILL_END}"


def make_highlight_jinja_env() -> Environment:
    """Создаёт Jinja2 Environment с autoescape=True и finalize-разметкой."""
    return Environment(autoescape=True, finalize=_finalize_filled)


def _nearest_paragraph(el):
    cur = el.getparent()
    w_p = qn("w:p")
    while cur is not None:
        if cur.tag == w_p:
            return cur
        cur = cur.getparent()
    return None


def _highlight_filled_in_paragraph(p_el) -> None:
    """State-machine по <w:r> внутри абзаца <w:p>: выделяет жёлтым сегменты
    между FILL_START и FILL_END, сохраняя форматирование и переносы <w:br/>."""
    w_r = qn("w:r")
    w_rPr = qn("w:rPr")
    w_t = qn("w:t")

    runs = [r for r in p_el.findall(".//" + w_r) if _nearest_paragraph(r) is p_el]
    if not runs:
        return

    in_fill = False
    for r_el in runs:
        # Быстрая проверка: если нет маркеров и state снаружи False — ран не трогаем
        has_marker = False
        for t_el in r_el.findall(w_t):
            txt = t_el.text or ""
            if FILL_START in txt or FILL_END in txt:
                has_marker = True
                break
        if not has_marker and not in_fill:
            continue

        tokens: list[tuple[str, Any, bool]] = []
        for child in list(r_el):
            if child.tag == w_rPr:
                continue
            if child.tag == w_t:
                txt = child.text or ""
                if not txt:
                    continue
                for part in _FILL_SPLIT_RE.split(txt):
                    if not part:
                        continue
                    if part == FILL_START:
                        in_fill = True
                    elif part == FILL_END:
                        in_fill = False
                    else:
                        tokens.append(("t", part, in_fill))
            else:
                tokens.append(("el", child, in_fill))

        if not tokens:
            # Ран содержал только маркеры — удаляем пустой ран
            parent = r_el.getparent()
            if parent is not None:
                parent.remove(r_el)
            continue

        states = {tok[2] for tok in tokens}
        if len(states) == 1:
            only_hl = next(iter(states))
            # Обновляем тексты <w:t> на месте
            for child in list(r_el):
                if child.tag == w_t and child.text:
                    cleaned = child.text.replace(FILL_START, "").replace(FILL_END, "")
                    child.text = cleaned
                    if cleaned:
                        child.set(_XML_SPACE, "preserve")
            if only_hl:
                set_yellow_highlight(r_el)
            continue

        # Смешанные состояния в одном <w:r> — разрезаем на группы по флагу highlighted
        parent = r_el.getparent()
        if parent is None:
            continue
        insert_idx = parent.index(r_el)
        orig_rPr = r_el.find(w_rPr)

        groups: list[tuple[bool, list[tuple[str, Any]]]] = []
        for kind, payload, hl_flag in tokens:
            if not groups or groups[-1][0] != hl_flag:
                groups.append((hl_flag, [(kind, payload)]))
            else:
                groups[-1][1].append((kind, payload))

        for hl_flag, grp_tokens in groups:
            new_r = OxmlElement("w:r")
            if orig_rPr is not None:
                new_r.append(copy.deepcopy(orig_rPr))
            for kind, payload in grp_tokens:
                if kind == "t":
                    new_t = OxmlElement("w:t")
                    new_t.text = payload
                    new_t.set(_XML_SPACE, "preserve")
                    new_r.append(new_t)
                else:
                    new_r.append(copy.deepcopy(payload))
            if hl_flag:
                set_yellow_highlight(new_r)
            parent.insert(insert_idx, new_r)
            insert_idx += 1

        parent.remove(r_el)


def _strip_stray_markers(root) -> None:
    """Гарантирует отсутствие PUA-маркеров во всех текстовых узлах XML."""
    for el in root.iter():
        if el.text and (FILL_START in el.text or FILL_END in el.text):
            el.text = el.text.replace(FILL_START, "").replace(FILL_END, "")
        if el.tail and (FILL_START in el.tail or FILL_END in el.tail):
            el.tail = el.tail.replace(FILL_START, "").replace(FILL_END, "")


def _process_xml_root(root) -> None:
    w_p = qn("w:p")
    seen: set[int] = set()
    for p_el in root.findall(".//" + w_p):
        pid = id(p_el)
        if pid not in seen:
            seen.add(pid)
            _highlight_filled_in_paragraph(p_el)
    _strip_stray_markers(root)


def _strip_core_properties_markers(doc) -> None:
    core = getattr(doc, "core_properties", None)
    if core is None:
        return
    for prop in ("author", "comments", "identifier", "language", "subject", "title"):
        val = getattr(core, prop, None)
        if isinstance(val, str) and (FILL_START in val or FILL_END in val):
            setattr(core, prop, val.replace(FILL_START, "").replace(FILL_END, ""))


def highlight_filled_markers_in_doc(doc) -> None:
    """Выделяет жёлтым автозаполненные фрагменты во всём документе
    (тело, таблицы, надписи, колонтитулы, сноски) и чистит PUA-маркеры."""
    if doc is None:
        return

    roots = []
    if getattr(doc, "_element", None) is not None:
        roots.append(doc._element)

    part = getattr(doc, "_part", None)
    if part is not None:
        for rel in getattr(part, "rels", {}).values():
            reltype = getattr(rel, "reltype", "") or ""
            if reltype.endswith("/header") or reltype.endswith("/footer"):
                target = getattr(rel, "target_part", None)
                target_el = getattr(target, "element", None)
                if target_el is not None:
                    roots.append(target_el)

    seen_roots: set[int] = set()
    for root in roots:
        rid = id(root)
        if rid not in seen_roots:
            seen_roots.add(rid)
            _process_xml_root(root)

    # Сноски (footnotes) хранятся в docxtpl как байтовый _blob
    pkg = getattr(part, "package", None) if part is not None else None
    if pkg is not None:
        footnotes_ct = (
            "application/vnd.openxmlformats-officedocument"
            ".wordprocessingml.footnotes+xml"
        )
        for p_item in getattr(pkg, "parts", ()):
            if getattr(p_item, "content_type", None) == footnotes_ct:
                blob = getattr(p_item, "_blob", None)
                if isinstance(blob, (bytes, bytearray)) and (
                    FILL_START.encode("utf-8") in blob or FILL_END.encode("utf-8") in blob
                ):
                    f_root = etree.fromstring(bytes(blob))
                    _process_xml_root(f_root)
                    p_item._blob = etree.tostring(
                        f_root, xml_declaration=True, encoding="UTF-8", standalone=True
                    )

    _strip_core_properties_markers(doc)
