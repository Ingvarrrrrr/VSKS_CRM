"""Парсинг HTML-страниц и классификация ошибок proverkacheka.com.

Вынесено из app/services/receipts_parsing.py для соблюдения ПРАВИЛА №5 (< 500 строк);
все публичные символы реэкспортируются из receipts_parsing.py.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import re as _re

from app.utils.numbers import to_decimal


def _extract_items_from_proverkacheka_html(html: str) -> list:
    """Phase 26-EE/MM: парсер HTML-таблицы товаров от proverkacheka.com.
    Парсит и НДС-строки (b-check_vblock-last с 'НДС со ставкой X%').
    """
    if not html or not isinstance(html, str):
        return []

    def _clean(s):
        s = _re.sub(r'<[^>]+>', '', s)
        s = s.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        return s.strip()

    out = []
    current_item = None
    all_rows = _re.findall(
        r'<tr[^>]*class="([^"]*b-check_item[^"]*)"[^>]*>(.*?)</tr>',
        html,
        flags=_re.DOTALL,
    )
    for class_attr, row in all_rows:
        cells = _re.findall(r'<td[^>]*>(.*?)</td>', row, flags=_re.DOTALL)
        cleaned = [_clean(c) for c in cells]
        is_first = 'b-check_vblock-first' in class_attr
        is_last = 'b-check_vblock-last' in class_attr
        if is_first and len(cleaned) >= 5:
            # Новая позиция: cells [№, name, price, qty, sum]
            try:
                name = cleaned[1]
                # Единый разборщик чисел (Правило №6, app/utils/numbers.py) —
                # replace(',', '.') "в лоб" ломает точку-разделитель тысяч
                # (см. дефект позиции закупки id=3166, 2026-09-14).
                price = float(to_decimal(cleaned[2]) or 0)
                qty = float(to_decimal(cleaned[3]) or 1)
                sm = float(to_decimal(cleaned[4]) or 0)
                if not name:
                    current_item = None
                    continue
                current_item = {
                    'name': name,
                    'quantity': qty,
                    'qty': qty,
                    'price': price,
                    'sum': sm,
                    'vat_rate': None,
                }
                out.append(current_item)
            except Exception:
                current_item = None
                continue
        elif is_last and current_item is not None:
            # НДС-строка позиции: ищем "НДС со ставкой X%"
            for c in cleaned:
                m = _re.search(r'НДС\s*со\s*ставкой\s*(\d+(?:[.,]\d+)?)\s*%', c)
                if m:
                    rate = m.group(1).replace(',', '.')
                    current_item['vat_rate'] = f"{rate}%"
                    break
            current_item = None  # next first opens new item
    return out


def _parse_proverkacheka_html_receipt(html: str) -> dict:
    """Извлечь чек целиком (шапка + позиции) из сохранённой HTML-страницы
    proverkacheka.com — используется загрузкой .html/.htm файла.
    """
    if not html or not isinstance(html, str):
        return {'items': []}

    items = _extract_items_from_proverkacheka_html(html)

    text = _re.sub(r'<[^>]+>', ' ', html)
    text = (
        text.replace('&nbsp;', ' ')
        .replace('&amp;', '&')
        .replace('&lt;', '<')
        .replace('&gt;', '>')
    )
    text = _re.sub(r'\s+', ' ', text)

    def _search(pattern):
        return _re.search(pattern, text, flags=_re.IGNORECASE)

    seller_inn = None
    m = _search(r'ИНН[:\s№]*([0-9]{10,12})')
    if m:
        seller_inn = m.group(1)

    fiscal_drive_number = None
    m = _search(r'\bФН[:\s№]*([0-9]{10,20})')
    if m:
        fiscal_drive_number = m.group(1)

    fiscal_document_number = None
    m = _search(r'\bФД[:\s№]*([0-9]{1,10})\b')
    if m:
        try:
            fiscal_document_number = int(m.group(1))
        except ValueError:
            fiscal_document_number = None

    fiscal_sign = None
    m = _search(r'\bФП[Д]?[:\s№]*([0-9]{6,15})')
    if m:
        fiscal_sign = m.group(1)

    total_sum = None
    m = _search(r'ИТОГ[О]?[:\s]*([0-9][0-9\s.,]*[0-9])')
    if m:
        total_sum = to_decimal(m.group(1))

    receipt_datetime = None
    m = _search(r'(\d{2}\.\d{2}\.\d{4})\D{1,6}(\d{2}:\d{2})')
    if m:
        try:
            receipt_datetime = datetime.strptime(f"{m.group(1)} {m.group(2)}", '%d.%m.%Y %H:%M')
        except Exception:
            receipt_datetime = None

    return {
        'fiscal_drive_number': fiscal_drive_number,
        'fiscal_document_number': fiscal_document_number,
        'fiscal_sign': fiscal_sign,
        'receipt_datetime': receipt_datetime,
        'total_sum': total_sum,
        'seller_name': None,
        'seller_inn': seller_inn,
        'items': items,
    }


def _merge_duplicate_receipt_items(items: list) -> list:
    """Схлопнуть строки одного чека с одинаковыми (name, price, nds, vat_rate)."""
    if not items:
        return []
    groups: dict = {}
    order: list = []
    for it in items:
        if not isinstance(it, dict):
            continue
        name = str(it.get('name') or '').strip()
        name_norm = name.lower()
        price = to_decimal(it.get('price'))
        price_key = str(price.quantize(Decimal('0.01'))) if price is not None else None
        key = (name_norm, price_key, it.get('nds'), it.get('vat_rate'))

        qty = to_decimal(it.get('quantity') if it.get('quantity') is not None else it.get('qty'))
        if qty is None:
            qty = Decimal('1')
        raw_sum = it.get('sum') if it.get('sum') is not None else it.get('total')
        line_sum = to_decimal(raw_sum)
        if line_sum is None and price is not None:
            line_sum = (price * qty).quantize(Decimal('0.01'))
        if line_sum is None:
            line_sum = Decimal('0')

        if key not in groups:
            merged = dict(it)
            merged['name'] = name
            merged['quantity'] = qty
            merged['qty'] = qty
            merged['sum'] = line_sum
            if 'total' in merged:
                merged['total'] = line_sum
            groups[key] = merged
            order.append(key)
        else:
            merged = groups[key]
            merged['quantity'] = (merged.get('quantity') or Decimal('0')) + qty
            merged['qty'] = merged['quantity']
            merged['sum'] = (merged.get('sum') or Decimal('0')) + line_sum
            if 'total' in merged:
                merged['total'] = merged['sum']
    return [groups[k] for k in order]


def classify_proverkacheka_error(msg_str: str) -> dict:
    """Разобрать текст ошибки proverkacheka.com/ФНС в понятный код+сообщение.

    Возвращает {"status": int, "code": str, "message": str, "hint": str|None}.
    """
    msg = (msg_str or "").strip()
    low = msg.lower()

    is_rate_limit = (
        ("превышен" in low or "превышено" in low)
        and ("запрос" in low or "обращен" in low or "лимит" in low)
    )
    if is_rate_limit:
        return {
            "status": 429,
            "code": "FNS_RATE_LIMIT",
            "message": "proverkacheka.com временно ограничил частоту запросов с этого токена. Попробуйте через 1–2 минуты — либо приложите фото/PDF чека и введите данные вручную сейчас.",
            "hint": msg or None,
        }

    pending_markers = (
        "недоступен", "недоступн", "обраб", "ожида", "поступ", "24 час",
        "24ч", "сутки", "суток", "будет доступ", "не готов", "в очеред",
        "повтор", "уже",
    )
    if any(m in low for m in pending_markers):
        return {
            "status": 409,
            "code": "RECEIPT_PENDING",
            "message": (
                "ФНС ещё не вернула данные по этому чеку — обработка может занимать "
                "до 24 часов. Приложите фото/PDF чека и введите данные вручную сейчас, "
                "либо вернитесь к загрузке позже."
            ),
            "hint": msg or None,
        }

    if msg:
        return {
            "status": 400,
            "code": "RECEIPT_NOT_FOUND",
            "message": f"Чек не найден в ФНС: {msg}",
            "hint": msg,
        }
    return {
        "status": 400,
        "code": "RECEIPT_NOT_FOUND",
        "message": "Чек не найден в ФНС (proverkacheka.com)",
        "hint": None,
    }
