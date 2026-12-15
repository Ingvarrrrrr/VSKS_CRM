"""XSS-санитизация HTML и общие парсеры CSS/цветов для конструктора шаблонов."""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup
from docx.enum.text import WD_ALIGN_PARAGRAPH

JINJA_TAG_RE = re.compile(r"(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", re.DOTALL)
_SAFE_IMG_SRC_RE = re.compile(
    r"^(?:data:image/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=\s]+|https?://[^\s]+)$",
    re.IGNORECASE,
)
_SAFE_HREF_RE = re.compile(r"^(?:https?://|mailto:|#|/)", re.IGNORECASE)
_DANGEROUS_TAGS = ("script", "iframe", "object", "embed", "link", "meta", "base", "form", "style")

HIGHLIGHT_TO_HEX = {
    "yellow": "#FFF59D",
    "green": "#C8E6C9",
    "cyan": "#B2EBF2",
    "magenta": "#F8BBD0",
    "blue": "#BBDEFB",
    "red": "#FFCDD2",
    "lightGray": "#E0E0E0",
    "darkYellow": "#FFF176",
}

ALIGN_FROM_DOCX = {
    "left": "left",
    "start": "left",
    "center": "center",
    "right": "right",
    "end": "right",
    "both": "justify",
    "distribute": "justify",
}

ALIGN_TO_DOCX = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}


def sanitize_editor_html(raw_html: str) -> str:
    """Удаляет опасные теги (<script>, <iframe>, ...), on*-атрибуты и небезопасные URL."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag_name in _DANGEROUS_TAGS:
        for el in soup.find_all(tag_name):
            el.decompose()
    for el in soup.find_all(True):
        for attr in list(el.attrs.keys()):
            low = attr.lower()
            if low.startswith("on"):
                del el.attrs[attr]
                continue
            val = el.attrs.get(attr)
            if isinstance(val, list):
                val = " ".join(str(v) for v in val)
            val_str = str(val or "").strip()
            if low == "style":
                if re.search(r"(expression\s*\(|javascript:|vbscript:|url\s*\()", val_str, re.I):
                    del el.attrs[attr]
            elif low == "src":
                if el.name != "img" or not _SAFE_IMG_SRC_RE.match(val_str):
                    del el.attrs[attr]
            elif low == "href":
                if not _SAFE_HREF_RE.match(val_str):
                    del el.attrs[attr]
    return str(soup)


def parse_css_props(style_str: str | None) -> dict[str, str]:
    props: dict[str, str] = {}
    if not style_str:
        return props
    for chunk in style_str.split(";"):
        if ":" not in chunk:
            continue
        k, v = chunk.split(":", 1)
        k_norm = k.strip().lower()
        v_norm = v.strip()
        if k_norm and v_norm:
            props[k_norm] = v_norm
    return props


def parse_color_hex(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip().lower()
    named = {"yellow": "FFFF00", "red": "FF0000", "blue": "0000FF", "green": "008000", "black": "000000", "white": "FFFFFF"}
    if s in named:
        return named[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3 and all(c in "0123456789abcdef" for c in h):
            return "".join(c * 2 for c in h).upper()
        if len(h) == 6 and all(c in "0123456789abcdef" for c in h):
            return h.upper()
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", s)
    if m:
        r, g, b = (max(0, min(255, int(m.group(i)))) for i in (1, 2, 3))
        return f"{r:02X}{g:02X}{b:02X}"
    return None


def parse_font_size_pt(val: str | None) -> float | None:
    if not val:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(pt|px)$", val.strip().lower())
    if not m:
        return None
    num = float(m.group(1))
    pt = num if m.group(2) == "pt" else num * 0.75
    return pt if 4.0 <= pt <= 72.0 else None


def split_by_style(text: str, styles: list[dict[str, Any]]) -> list[tuple[str, str, dict[str, Any]]]:
    if not text:
        return []
    out: list[tuple[str, str, dict[str, Any]]] = []
    cur_start = 0
    for i in range(1, len(text)):
        if styles[i] != styles[cur_start]:
            out.append(("text", text[cur_start:i], styles[cur_start]))
            cur_start = i
    out.append(("text", text[cur_start:], styles[cur_start]))
    return out
