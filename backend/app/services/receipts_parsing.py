"""Pure parsing/extraction logic for fiscal receipts (no DB, no HTTP).

Split out of app/routers/purchase_receipts.py (Правило №5, сессия 2026-09-08);
ФФД-справочники и генератор QR вынесены в app/services/receipts_ffd.py.

Historical import path app.routers.purchase_receipts re-exports every public
name here — external callers (contractors.py, diag.py, purchases.py,
backfills.py, purchase_items_import.py) keep working unchanged.
"""
from decimal import Decimal

from app.services.receipts_ffd import (  # noqa: F401
    NDS_CODE_TO_RATE_STR,
    VAT_TAX_SUM_KEYS,
    _build_qr_string,
    _clean_int_str,
    _clean_item_name,
    _clean_str,
    _extract_amounts_nds_entries,
    _extract_metadata,
    _extract_raw_qr_string,
    _get_raw_receipt,
    _items_for_render,
    _kop_to_rub,
    _nds_code_to_rate_str,
    _parse_dt,
    _parse_int,
    _parse_qr_string,
    _smart_sum_to_rub,
    _unwrap_fns_receipt,
)
from app.services.receipts_proverkacheka import (  # noqa: F401
    _extract_items_from_proverkacheka_html,
    _merge_duplicate_receipt_items,
    _parse_proverkacheka_html_receipt,
    classify_proverkacheka_error,
)


def _compute_total_vat_from_receipt(r: dict, qr_total: Decimal | None = None) -> Decimal | None:
    if r.get("ndsSum") is not None:
        return _smart_sum_to_rub(r.get("ndsSum"), qr_total)
    has_any_vat_tag = False
    vat_acc = Decimal("0.00")
    for key in VAT_TAX_SUM_KEYS:
        val = r.get(key)
        if val is not None:
            has_any_vat_tag = True
            amt = _smart_sum_to_rub(val)
            if amt is not None:
                vat_acc += amt
    if has_any_vat_tag and vat_acc > Decimal("0.00"):
        return vat_acc.quantize(Decimal("0.01"))
    nds_entries = _extract_amounts_nds_entries(r)
    if nds_entries:
        nds_acc = sum(
            (amt for code, _label, amt in nds_entries if code != 6),
            Decimal("0.00"),
        )
        return nds_acc.quantize(Decimal("0.01"))
    if has_any_vat_tag:
        return vat_acc.quantize(Decimal("0.01"))
    if r.get("nds0") is not None or r.get("ndsNo") is not None:
        return Decimal("0.00")
    return None


def _parse_fns_json_receipt(raw: dict) -> dict:
    """Map a single FNS-mobile-app JSON entry -> dict with internal field names."""
    r = _unwrap_fns_receipt(raw)
    raw_qr = _extract_raw_qr_string(raw)
    qr_parsed = _parse_qr_string(raw_qr) if raw_qr else {}
    qr_total = qr_parsed.get("total_sum")
    meta = _extract_metadata(raw)

    items = []
    for it in (r.get("items") or []):
        if not isinstance(it, dict):
            continue
        try:
            qty = Decimal(str(it.get("quantity") or 1))
        except Exception:
            qty = Decimal("1")
        items.append({
            "name": _clean_item_name(it.get("name")),
            "quantity": qty,
            "price": _smart_sum_to_rub(it.get("price")),
            "sum": _smart_sum_to_rub(it.get("sum")),
            "nds": it.get("nds"),
            "vat_rate": _nds_code_to_rate_str(it.get("nds")),
        })

    raw_tax = r.get("appliedTaxationType") if r.get("appliedTaxationType") is not None else r.get("taxationType")

    fn = _clean_int_str(
        r.get("fiscalDriveNumber") if r.get("fiscalDriveNumber") is not None else r.get("fn"),
        64,
        strip_spaces=True,
    ) or qr_parsed.get("fiscal_drive_number")

    fd_raw = (
        r.get("fiscalDocumentNumber")
        if r.get("fiscalDocumentNumber") is not None
        else (r.get("fd") if r.get("fd") is not None else r.get("fiscalDocumentNum"))
    )
    fd = _parse_int(fd_raw)
    if fd is None:
        fd = qr_parsed.get("fiscal_document_number")

    fp_raw = (
        r.get("fiscalSign")
        if r.get("fiscalSign") is not None
        else (
            r.get("fiscalDocumentSign")
            if r.get("fiscalDocumentSign") is not None
            else (r.get("fpd") if r.get("fpd") is not None else r.get("fp"))
        )
    )
    fp = _clean_int_str(fp_raw, 32, strip_spaces=True) or qr_parsed.get("fiscal_sign")

    dt = (
        _parse_dt(r.get("dateTime") if r.get("dateTime") is not None else r.get("receiptDateTime"))
        or qr_parsed.get("receipt_datetime")
        or _parse_dt(meta.get("receiveDate"))
    )

    total_sum = _smart_sum_to_rub(r.get("totalSum"), qr_total)
    if total_sum is None:
        total_sum = qr_total

    return {
        "fiscal_drive_number": fn,
        "fiscal_document_number": fd,
        "fiscal_sign": fp,
        "kkt_reg_id": _clean_str(r.get("kktRegId") or r.get("kktNumber"), 64),
        "receipt_datetime": dt,
        "total_sum": total_sum,
        "cash_sum": _smart_sum_to_rub(r.get("cashTotalSum")),
        "ecash_sum": _smart_sum_to_rub(r.get("ecashTotalSum")),
        "prepaid_sum": _smart_sum_to_rub(r.get("prepaidSum")),
        "nds_sum": _compute_total_vat_from_receipt(r, qr_total),
        "seller_name": _clean_str(r.get("user") or r.get("sellerName"), 500),
        "seller_inn": _clean_str(r.get("userInn") or r.get("sellerInn"), 20),
        "retail_place": _clean_str(r.get("retailPlace"), 500),
        "retail_place_address": _clean_str(r.get("retailPlaceAddress"), 1000),
        "operator": _clean_str(r.get("operator"), 200),
        "operator_inn": _clean_str(r.get("operatorInn"), 20),
        "taxation_type": _parse_int(raw_tax),
        "items": items,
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
    name_a = (getattr(item_a, "item_name", None) or "").strip().lower()
    name_b = str(item_b.get("name") or "").strip().lower()
    if name_a and name_b:
        sim = difflib.SequenceMatcher(None, name_a, name_b).ratio()
        if sim >= 0.7:
            score += 1
    try:
        qa = Decimal(str(item_a.quantity or 0))
        qb = Decimal(str(item_b.get("quantity") or item_b.get("qty") or 0))
        if qa > 0 and qb > 0:
            ratio = abs(qa - qb) / max(qa, qb)
            if ratio <= Decimal("0.01"):
                score += 1
    except Exception:
        pass
    try:
        pa = Decimal(str(item_a.unit_price or 0))
        pb = Decimal(str(item_b.get("price") or 0))
        if abs(pa - pb) <= Decimal("0.01"):
            score += 1
    except Exception:
        pass
    try:
        ta = Decimal(str(item_a.total_price or 0))
        tb_raw = item_b.get("sum") or item_b.get("total")
        tb = Decimal(str(tb_raw or 0))
        if abs(ta - tb) <= Decimal("0.01"):
            score += 1
    except Exception:
        pass
    return score


def _extract_items(raw) -> list:
    """Pull items out of the raw_json regardless of FNS shape variant."""
    if not isinstance(raw, dict):
        return []
    rcpt = _unwrap_fns_receipt(raw)
    items_src = rcpt.get("items") if isinstance(rcpt, dict) else None
    if items_src is None:
        items_src = raw.get("items")
    if isinstance(items_src, list) and items_src:
        out = []
        for it in items_src:
            if not isinstance(it, dict):
                continue
            try:
                qty = float(it.get("quantity") or 1)
            except Exception:
                qty = 1.0
            price_dec = _smart_sum_to_rub(it.get("price"))
            sum_dec = _smart_sum_to_rub(it.get("sum"))
            out.append({
                "name": _clean_item_name(it.get("name")),
                "quantity": qty,
                "qty": qty,
                "price": float(price_dec) if price_dec is not None else 0.0,
                "sum": float(sum_dec) if sum_dec is not None else 0.0,
                "nds": it.get("nds"),
                "vat_rate": _nds_code_to_rate_str(it.get("nds")),
            })
        if out:
            return out
    pv = raw.get("proverkacheka")
    if isinstance(pv, dict):
        data = pv.get("data")
        if isinstance(data, dict):
            pvj = data.get("json")
            if isinstance(pvj, dict):
                json_items = pvj.get("items")
                if isinstance(json_items, list) and json_items:
                    return _extract_items({"items": json_items})
            html = data.get("html")
            if html:
                return _extract_items_from_proverkacheka_html(html)
    return []
