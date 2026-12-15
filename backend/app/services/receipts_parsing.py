"""Pure parsing/extraction logic for fiscal receipts (no DB, no HTTP).

Split out of app/routers/purchase_receipts.py (Правило №5, сессия 2026-09-08):
this module holds the FNS-JSON / QR-string / proverkacheka-HTML parsers and
the item-matching heuristic shared by receipt creation (receipts_creation.py),
recompute (receipts_recompute.py) and rendering (receipts_render.py).

Historical import path app.routers.purchase_receipts re-exports every public
name here — external callers (contractors.py, diag.py, purchases.py,
backfills.py, purchase_items_import.py) keep working unchanged.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation

from app.services.receipts_proverkacheka import (  # noqa: F401
    _extract_items_from_proverkacheka_html,
    _merge_duplicate_receipt_items,
    _parse_proverkacheka_html_receipt,
    classify_proverkacheka_error,
)
from app.utils.numbers import to_decimal


def _clean_str(val, max_len: int) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s[:max_len] if s else None


def _parse_int(val) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    try:
        return int(str(val).strip())
    except (TypeError, ValueError):
        return None


def _unwrap_fns_receipt(raw) -> dict:
    """Извлечь словарь чека из разных форм ответа ФНС / proverkacheka / выгрузок."""
    if not isinstance(raw, dict):
        return {}
    ticket = raw.get('ticket')
    if isinstance(ticket, dict):
        doc = ticket.get('document')
        if isinstance(doc, dict) and isinstance(doc.get('receipt'), dict):
            return doc['receipt']
    doc = raw.get('document')
    if isinstance(doc, dict) and isinstance(doc.get('receipt'), dict):
        return doc['receipt']
    data = raw.get('data')
    if isinstance(data, dict) and isinstance(data.get('json'), dict):
        return data['json']
    if isinstance(raw.get('receipt'), dict):
        return raw['receipt']
    return raw


def _kop_to_rub(v):
    """Convert копейки → рубли. Accepts None / int / float / str."""
    if v is None:
        return None
    try:
        return (Decimal(str(v)) / Decimal('100')).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_dt(value):
    if value is None or isinstance(value, bool) or value == '':
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is not None else value
    if isinstance(value, (int, float)):
        if value <= 0:
            return None
        try:
            ts = float(value)
            if abs(ts) > 1e11:
                ts /= 1000.0
            return datetime.fromtimestamp(ts)
        except (OSError, OverflowError, ValueError):
            return None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
            return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
        except Exception:
            return None
    return None


def _parse_fns_json_receipt(raw: dict) -> dict:
    """Map a single FNS-mobile-app JSON entry → dict with internal field names."""
    r = _unwrap_fns_receipt(raw)

    items = []
    for it in (r.get('items') or []):
        if not isinstance(it, dict):
            continue
        try:
            qty = Decimal(str(it.get('quantity') or 1))
        except Exception:
            qty = Decimal('1')
        items.append({
            'name': str(it.get('name') or '').strip(),
            'quantity': qty,
            'price': _kop_to_rub(it.get('price')),
            'sum': _kop_to_rub(it.get('sum')),
            'nds': it.get('nds'),
            # Phase 26-fff: map ФФД nds-code → vat_rate string at parse time so
            # _create_receipt_with_items / _recompute_from_receipts_core can
            # write it into PurchaseItem.vat_rate. Без этого vat_rate всегда
            # был None для JSON-импорта (только HTML-парсер ставил vat_rate).
            'vat_rate': _nds_code_to_rate_str(it.get('nds')),
        })

    raw_tax = r.get('appliedTaxationType') if r.get('appliedTaxationType') is not None else r.get('taxationType')

    return {
        'fiscal_drive_number': _clean_str(r.get('fiscalDriveNumber'), 64),
        'fiscal_document_number': _parse_int(r.get('fiscalDocumentNumber')),
        'fiscal_sign': _clean_str(r.get('fiscalSign'), 32),
        'kkt_reg_id': _clean_str(r.get('kktRegId'), 64),
        'receipt_datetime': _parse_dt(r.get('dateTime')),
        'total_sum': _kop_to_rub(r.get('totalSum')),
        'cash_sum': _kop_to_rub(r.get('cashTotalSum')),
        'ecash_sum': _kop_to_rub(r.get('ecashTotalSum')),
        'prepaid_sum': _kop_to_rub(r.get('prepaidSum')),
        'nds_sum': _kop_to_rub(r.get('ndsSum')),
        'seller_name': _clean_str(r.get('user'), 500),
        'seller_inn': _clean_str(r.get('userInn'), 20),
        'retail_place': _clean_str(r.get('retailPlace'), 500),
        'retail_place_address': _clean_str(r.get('retailPlaceAddress'), 1000),
        'operator': _clean_str(r.get('operator'), 200),
        'operator_inn': _clean_str(r.get('operatorInn'), 20),
        'taxation_type': _parse_int(raw_tax),
        'items': items,
    }


def _parse_qr_string(qr: str) -> dict:
    """Parse QR string `t=...&s=...&fn=...&i=...&fp=...&n=...` → dict."""
    parts = {}
    for chunk in (qr or '').strip().split('&'):
        if '=' in chunk:
            k, v = chunk.split('=', 1)
            parts[k.strip()] = v.strip()

    dt = None
    if 't' in parts:
        s = parts['t']
        for fmt in ('%Y%m%dT%H%M%S', '%Y%m%dT%H%M'):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except Exception:
                continue

    total = None
    if 's' in parts:
        try:
            total = Decimal(parts['s'])
        except Exception:
            total = None

    fd_num = None
    if parts.get('i', '').isdigit():
        fd_num = int(parts['i'])

    return {
        'fiscal_drive_number': parts.get('fn') or None,
        'fiscal_document_number': fd_num,
        'fiscal_sign': parts.get('fp') or None,
        'receipt_datetime': dt,
        'total_sum': total,
    }


def _items_match_score(item_a, item_b) -> int:
    """
    Phase 26-BB: возвращает количество совпавших полей (0-4) для сопоставления
    позиции из БД (item_a — ORM объект) и позиции из raw_json чека (item_b — dict).
    Поля: name (similarity >= 0.7), quantity, unit_price, total_price.
    item_b['price'] и item_b['sum'] — уже в рублях (прошли через _extract_items или _parse_fns_json_receipt).
    """
    import difflib
    score = 0
    # name
    name_a = (getattr(item_a, 'item_name', None) or '').strip().lower()
    name_b = str(item_b.get('name') or '').strip().lower()
    if name_a and name_b:
        sim = difflib.SequenceMatcher(None, name_a, name_b).ratio()
        if sim >= 0.7:
            score += 1
    # quantity
    try:
        qa = Decimal(str(item_a.quantity or 0))
        qb = Decimal(str(item_b.get('quantity') or item_b.get('qty') or 0))
        if qa > 0 and qb > 0:
            ratio = abs(qa - qb) / max(qa, qb)
            if ratio <= Decimal('0.01'):
                score += 1
    except Exception:
        pass
    # unit_price
    try:
        pa = Decimal(str(item_a.unit_price or 0))
        pb = Decimal(str(item_b.get('price') or 0))
        if abs(pa - pb) <= Decimal('0.01'):
            score += 1
    except Exception:
        pass
    # total_price
    try:
        ta = Decimal(str(item_a.total_price or 0))
        tb_raw = item_b.get('sum') or item_b.get('total')
        tb = Decimal(str(tb_raw or 0))
        if abs(ta - tb) <= Decimal('0.01'):
            score += 1
    except Exception:
        pass
    return score


# ФФД 1.2 тег 1199 «Ставка НДС» → строка ставки для PurchaseItem.vat_rate.
# None — неизвестный/нераспознанный код (реальная ошибка парсинга).
#
# Коды 3/4/9/10/12 — «расчётные» ставки ФНС (НДС уже включён в цену, ставка
# в квитанции пишется как X/(100+X), напр. 20/120). Владелец (2026-09-30,
# позиция «ЛУКОЙЛ МОТО 2Т» — vat_rate хранился буквально как "22/122", сумма
# НДС в документе считалась 0,00, потому что _parse_vat_rate_percent не умеет
# делить дроби): «преобразовывать к 22%, а не писать тупо из чека» — храним
# ту же числовую ставку X% сразу здесь, единообразно с обычными кодами
# 1/2/5/7/8/11. Смысл ставки (расчётная/обычная) для суммы НДС не различается —
# в обоих случаях total_price уже включает НДС (см. useVatCalc.ts docstring),
# формула НДС = total*X/(100+X) одна и та же.
#
# Код 6 («НДС не облагается») — владелец (2026-09-30, позиция из чека с
# vat_rate=None): «если из чека получены данные, что НДС нет — это не ошибка,
# это данные: ставка «без НДС»». Раньше код 6 мапился в None, что документный
# гейт (_require_per_item_vat_rate_for_doc в documents/templates.py) не отличал
# от «ставка ещё не выбрана» и требовал выбрать ставку у позиции, для которой
# чек уже сообщил ответ. 'Без НДС' — тот же литерал, что уже используется как
# явное значение построчной ставки (см. models/contract_item.py::vat_rate
# комментарий, useVatCalc.ts VAT_RATE_OPTIONS) — не второй механизм, тот же.
NDS_CODE_TO_RATE_STR = {
    1: "20%",
    2: "10%",
    3: "20%",
    4: "10%",
    5: "0%",
    6: "Без НДС",
    7: "5%",
    8: "7%",
    9: "5%",
    10: "7%",
    11: "22%",
    12: "22%",
}


def _nds_code_to_rate_str(code) -> str | None:
    """Маппит код ФФД 'nds' (тег 1199) в строку ставки ('22%', '5%', ...).

    code is None — тега 'nds' в строке чека нет вовсе. На практике это тоже
    значит «продавец НДС не выделил» (владелец, 2026-09-30) — та же 'Без НДС',
    что и явный код 6, а не «неизвестно» (см. комментарий у NDS_CODE_TO_RATE_STR).
    None возвращается только для нераспознанного числового кода."""
    if code is None:
        return "Без НДС"
    try:
        return NDS_CODE_TO_RATE_STR.get(int(code))
    except (TypeError, ValueError):
        return None


def _get_raw_receipt(r) -> dict:
    """Pull the FNS receipt sub-dict regardless of payload shape variant."""
    raw = getattr(r, 'raw_json', None) or {}
    return _unwrap_fns_receipt(raw)


def _build_qr_string(r) -> str:
    """Compose the canonical ФНС QR string `t=...&s=...&fn=...&i=...&fp=...&n=...`."""
    parts = []
    dt = getattr(r, 'receipt_datetime', None)
    if dt:
        try:
            parts.append(f"t={dt.strftime('%Y%m%dT%H%M')}")
        except Exception:
            pass
    total_sum = getattr(r, 'total_sum', None)
    if total_sum is not None:
        try:
            parts.append(f"s={float(total_sum):.2f}")
        except Exception:
            pass
    fn = getattr(r, 'fiscal_drive_number', None)
    if fn:
        parts.append(f"fn={fn}")
    fd = getattr(r, 'fiscal_document_number', None)
    if fd:
        parts.append(f"i={fd}")
    fp = getattr(r, 'fiscal_sign', None)
    if fp:
        parts.append(f"fp={fp}")
    raw = _get_raw_receipt(r)
    op = raw.get('operationType') or 1
    parts.append(f"n={op}")
    return '&'.join(parts)


def _extract_items(raw) -> list:
    """Pull items out of the raw_json regardless of FNS shape variant."""
    if not isinstance(raw, dict):
        return []
    rcpt = _unwrap_fns_receipt(raw)
    items_src = rcpt.get('items') if isinstance(rcpt, dict) else None
    if items_src is None:
        items_src = raw.get('items')
    if isinstance(items_src, list) and items_src:
        out = []
        for it in items_src:
            if not isinstance(it, dict):
                continue
            try:
                qty = float(it.get('quantity') or 1)
            except Exception:
                qty = 1.0
            try:
                price = float(it.get('price') or 0) / 100.0
            except Exception:
                price = 0.0
            try:
                sm = float(it.get('sum') or 0) / 100.0
            except Exception:
                sm = 0.0
            out.append({
                'name': str(it.get('name') or '').strip(),
                'quantity': qty,
                'qty': qty,
                'price': price,
                'sum': sm,
                'nds': it.get('nds'),
                'vat_rate': _nds_code_to_rate_str(it.get('nds')),
            })
        if out:
            return out
    # Phase 26-EE fallback: proverkacheka.com (JSON приоритетнее HTML — содержит
    # точные nds-коды; HTML парсер не извлекает nds=11 для ставки 22% т.к. в
    # рендере proverkacheka нет строки "НДС со ставкой 22%")
    pv = raw.get('proverkacheka')
    if isinstance(pv, dict):
        data = pv.get('data')
        if isinstance(data, dict):
            # Phase 26-ggg: JSON путь приоритет
            pvj = data.get('json')
            if isinstance(pvj, dict):
                json_items = pvj.get('items')
                if isinstance(json_items, list) and json_items:
                    return _extract_items({'items': json_items})
            html = data.get('html')
            if html:
                return _extract_items_from_proverkacheka_html(html)
    return []


def _items_for_render(r) -> list:
    """Items normalized to rubles for renderer use.

    raw_json items могут быть либо в копейках (original FFD JSON path)
    либо уже в рублях (proverkacheka.com fallback через _extract_items).
    Этот helper делает единый source of truth для рендеров.
    """
    raw = _get_raw_receipt(r)
    raw_items = raw.get('items') if isinstance(raw, dict) else None
    if isinstance(raw_items, list) and raw_items:
        # Original FFD shape — price/sum в копейках
        out = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            try:
                price_rub = float(it.get('price') or 0) / 100.0
            except Exception:
                price_rub = 0.0
            try:
                sum_rub = float(it.get('sum') or 0) / 100.0
            except Exception:
                sum_rub = 0.0
            # ndsSum тоже из копеек FFD
            nds_sum_kop = it.get('ndsSum')
            try:
                nds_sum_rub = float(nds_sum_kop) / 100.0 if nds_sum_kop is not None else None
            except Exception:
                nds_sum_rub = None
            out.append({**it, 'price_rub': price_rub, 'sum_rub': sum_rub, 'nds_sum_rub': nds_sum_rub})
        return out
    # Fallback path — _extract_items already returns price/sum в рублях
    items = _extract_items(r.raw_json or {})
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            price_rub = float(it.get('price') or 0)
        except Exception:
            price_rub = 0.0
        try:
            sum_rub = float(it.get('sum') or 0)
        except Exception:
            sum_rub = 0.0
        out.append({**it, 'price_rub': price_rub, 'sum_rub': sum_rub, 'nds_sum_rub': None})
    return out

