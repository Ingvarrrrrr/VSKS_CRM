"""SSOT разборки raw_json, генерации QR-строки ФНС и экстракции ФФД-полей (Правило №6)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from typing import Any

from app.services.receipts_ffd_constants import (  # noqa: F401
    FFD_VERSION_MAP,
    MEASURE_UNIT_RU,
    NDS_CODE_TO_RATE_STR,
    NDS_CODE_TO_VAT_TOTAL_LABEL,
    NDS_LABEL_RU,
    OPERATION_TYPE_RU,
    PAYMENT_TYPE_RU,
    PRODUCT_TYPE_RU,
    QR_UNAVAILABLE_MSG,
    TAXATION_RU,
    VAT_TAX_SUM_KEYS,
    VAT_TOTAL_FIELDS,
)
from app.services.receipts_qr import _build_qr_string_with_helpers, _parse_qr_string_with_helpers


def _clean_str(val: Any, max_len: int) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s[:max_len] if s else None


def _clean_item_name(val: Any) -> str:
    """Очищает наименование позиции чека от \\r/\\n/\\t по краям и внутри."""
    if val is None:
        return ""
    s = re.sub(r"[\r\n\t]+", " ", str(val))
    return re.sub(r" {2,}", " ", s).strip()


def _extract_amounts_nds_entries(raw: dict) -> list[tuple[int | None, str, Decimal]]:
    """Извлекает суммы НДС из блока ФФД 2026 `amountsReceiptNds.amountsNds`."""
    if not isinstance(raw, dict):
        return []
    arn = raw.get("amountsReceiptNds")
    entries = arn.get("amountsNds") if isinstance(arn, dict) else raw.get("amountsNds")
    if not isinstance(entries, list):
        return []
    out: list[tuple[int | None, str, Decimal]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        code = _parse_int(entry.get("nds"))
        amt = _smart_sum_to_rub(entry.get("ndsSum"))
        if amt is None:
            continue
        label = NDS_CODE_TO_VAT_TOTAL_LABEL.get(code) or (
            f"Сумма НДС (код {code})" if code is not None else "Сумма НДС"
        )
        out.append((code, label, amt))
    return out


def _clean_int_str(val: Any, max_len: int = 64, *, strip_spaces: bool = False) -> str | None:
    """Normalize int/float/str fiscal identifiers without trailing `.0`."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        s = str(val)
    elif isinstance(val, float):
        try:
            d = Decimal(str(val))
            s = str(int(d)) if d == d.to_integral_value() else str(val).strip()
        except (InvalidOperation, ValueError):
            s = str(val).strip()
    else:
        s = str(val).strip()
        if strip_spaces:
            s = re.sub(r"\s+", "", s)
        if re.fullmatch(r"\d+\.0+", s):
            s = s.split(".", 1)[0]
    if strip_spaces:
        s = re.sub(r"\s+", "", s)
    return s[:max_len] if s else None


def _parse_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val) if val.is_integer() else None
    try:
        s = str(val).strip()
        if not s:
            return None
        if re.fullmatch(r"-?\d+\.0+", s):
            s = s.split(".", 1)[0]
        return int(s)
    except (TypeError, ValueError):
        return None


def _unwrap_fns_receipt(raw: Any) -> dict:
    """Извлечь словарь чека из всех вариантов обёрток ФНС / proverkacheka / выгрузок."""
    if not isinstance(raw, dict):
        return {}
    curr: dict = raw
    for _ in range(5):
        ticket = curr.get("ticket")
        if isinstance(ticket, dict):
            doc = ticket.get("document")
            if isinstance(doc, dict):
                if isinstance(doc.get("receipt"), dict):
                    curr = doc["receipt"]
                    continue
                if isinstance(doc.get("bso"), dict):
                    curr = doc["bso"]
                    continue
        doc = curr.get("document")
        if isinstance(doc, dict):
            if isinstance(doc.get("receipt"), dict):
                curr = doc["receipt"]
                continue
            if isinstance(doc.get("bso"), dict):
                curr = doc["bso"]
                continue
        pv = curr.get("proverkacheka")
        if isinstance(pv, dict):
            pv_data = pv.get("data")
            if isinstance(pv_data, dict) and isinstance(pv_data.get("json"), dict):
                curr = pv_data["json"]
                continue
        data = curr.get("data")
        if isinstance(data, dict) and isinstance(data.get("json"), dict):
            curr = data["json"]
            continue
        if isinstance(curr.get("receipt"), dict):
            curr = curr["receipt"]
            continue
        if isinstance(curr.get("bso"), dict):
            curr = curr["bso"]
            continue
        break
    return curr


def _extract_raw_qr_string(raw: Any) -> str | None:
    """Достать исходную строку QR из верхнего уровня или вложенных обёрток."""
    if not isinstance(raw, dict):
        return None
    candidates: list[dict] = [raw]
    unwrapped = _unwrap_fns_receipt(raw)
    if unwrapped and unwrapped is not raw:
        candidates.append(unwrapped)
    pv = raw.get("proverkacheka")
    if isinstance(pv, dict):
        candidates.append(pv)
        if isinstance(pv.get("request"), dict):
            candidates.append(pv["request"])
        if isinstance(pv.get("data"), dict):
            candidates.append(pv["data"])
    for obj in candidates:
        if not isinstance(obj, dict):
            continue
        for key in ("qr", "qrraw", "qr_raw", "qrString", "qr_string"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return None


def _extract_metadata(raw: Any) -> dict:
    if not isinstance(raw, dict):
        return {}
    if isinstance(raw.get("metadata"), dict):
        return raw["metadata"]
    ticket = raw.get("ticket")
    if isinstance(ticket, dict) and isinstance(ticket.get("metadata"), dict):
        return ticket["metadata"]
    unwrapped = _unwrap_fns_receipt(raw)
    if isinstance(unwrapped.get("metadata"), dict):
        return unwrapped["metadata"]
    return {}


def _kop_to_rub(v: Any) -> Decimal | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        return (Decimal(str(v)) / Decimal("100")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _smart_sum_to_rub(v: Any, qr_total_rub: Decimal | None = None) -> Decimal | None:
    """Конвертация сумм ФФД в рубли с автоопределением копеек vs рублей."""
    if v is None or isinstance(v, bool) or v == "":
        return None
    if isinstance(v, int):
        return (Decimal(v) / Decimal("100")).quantize(Decimal("0.01"))
    if isinstance(v, Decimal):
        d = v
        if qr_total_rub is not None and abs(d - qr_total_rub) <= Decimal("0.01"):
            return d.quantize(Decimal("0.01"))
        return (d / Decimal("100")).quantize(Decimal("0.01")) if d == d.to_integral_value() else d.quantize(Decimal("0.01"))
    if isinstance(v, float):
        try:
            d = Decimal(str(v))
        except InvalidOperation:
            return None
        if qr_total_rub is not None:
            if abs(d - qr_total_rub) <= Decimal("0.01") and abs(d / Decimal("100") - qr_total_rub) > Decimal("0.01"):
                return d.quantize(Decimal("0.01"))
            if abs(d / Decimal("100") - qr_total_rub) <= Decimal("0.01"):
                return (d / Decimal("100")).quantize(Decimal("0.01"))
        if d != d.to_integral_value():
            return d.quantize(Decimal("0.01"))
        return (d / Decimal("100")).quantize(Decimal("0.01"))
    if isinstance(v, str):
        s = v.strip().replace(" ", "").replace("\u00a0", "").replace(",", ".")
        if not s:
            return None
        try:
            d = Decimal(s)
        except InvalidOperation:
            return None
        if "." in s:
            if qr_total_rub is not None and abs(d / Decimal("100") - qr_total_rub) <= Decimal("0.01"):
                return (d / Decimal("100")).quantize(Decimal("0.01"))
            return d.quantize(Decimal("0.01"))
        return (d / Decimal("100")).quantize(Decimal("0.01"))
    return _kop_to_rub(v)


def _parse_dt(value: Any) -> datetime | None:
    if value is None or isinstance(value, bool) or value == "":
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
        if re.fullmatch(r"\d+(?:\.\d+)?", s):
            try:
                return _parse_dt(float(s))
            except ValueError:
                pass
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
            "%Y%m%dT%H%M%S", "%Y%m%dT%H%M",
            "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y %H.%M",
        ):
            try:
                return datetime.strptime(s, fmt)
            except ValueError:
                continue
    return None


def _nds_code_to_rate_str(code: Any) -> str | None:
    if code is None:
        return "Без НДС"
    parsed = _parse_int(code)
    return NDS_CODE_TO_RATE_STR.get(parsed) if parsed is not None else None


def _get_raw_receipt(r: Any) -> dict:
    return _unwrap_fns_receipt(getattr(r, "raw_json", None) or {})


def _parse_qr_string(qr: str) -> dict:
    return _parse_qr_string_with_helpers(
        qr, parse_dt=_parse_dt, parse_int=_parse_int, clean_int_str=_clean_int_str
    )


def _build_qr_string(r: Any) -> str:
    """Сформировать валидную QR-строку ФНС из raw_json['qr']/колонок/raw_json."""
    return _build_qr_string_with_helpers(
        r,
        unwrap_fns_receipt=_unwrap_fns_receipt,
        extract_raw_qr_string=_extract_raw_qr_string,
        parse_qr_string=_parse_qr_string,
        parse_dt=_parse_dt,
        parse_int=_parse_int,
        clean_int_str=_clean_int_str,
        smart_sum_to_rub=_smart_sum_to_rub,
    )


def _resolve_item_unit(it: dict) -> str:
    for k in ("unit", "unitName"):
        val = it.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    measure = it.get("measure")
    if measure is None:
        return ""
    m_code = _parse_int(measure)
    if m_code is not None:
        return MEASURE_UNIT_RU.get(m_code, "")
    return measure.strip() if isinstance(measure, str) else ""


def _items_for_render(r: Any) -> list[dict]:
    """Единый SSOT-список позиций (цены в рублях + ФФД-атрибуты) для рендереров."""
    from app.services.receipts_proverkacheka import _extract_items_from_proverkacheka_html

    raw_outer = getattr(r, "raw_json", None) or {}
    raw = _unwrap_fns_receipt(raw_outer)
    raw_items = raw.get("items") if isinstance(raw, dict) else None
    out: list[dict] = []

    if isinstance(raw_items, list) and raw_items:
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            nds_kop = it.get("ndsSum")
            nds_code = _parse_int(it.get("nds"))
            nds_label = NDS_LABEL_RU.get(nds_code) if nds_code is not None else None
            if not nds_label:
                vr = it.get("vat_rate")
                nds_label = f"НДС {vr}" if vr and str(vr).strip().lower() != "без ндс" else "НДС не облагается"
            p_type = _parse_int(it.get("productType"))
            pay_type = _parse_int(it.get("paymentType"))
            out.append({
                **it,
                "name": _clean_item_name(it.get("name")),
                "quantity": float(it.get("quantity") or 1),
                "price_rub": float(_smart_sum_to_rub(it.get("price")) or 0),
                "sum_rub": float(_smart_sum_to_rub(it.get("sum")) or 0),
                "nds_sum_rub": float(_smart_sum_to_rub(nds_kop)) if nds_kop is not None else None,
                "nds": nds_code,
                "nds_label": nds_label,
                "productType": p_type,
                "product_type_label": PRODUCT_TYPE_RU.get(p_type, "") if p_type else "",
                "paymentType": pay_type,
                "payment_type_label": PAYMENT_TYPE_RU.get(pay_type, "") if pay_type else "",
                "unit": _resolve_item_unit(it),
            })
        return out

    pv = raw_outer.get("proverkacheka") if isinstance(raw_outer, dict) else None
    if isinstance(pv, dict) and isinstance(pv.get("data"), dict) and pv["data"].get("html"):
        for it in _extract_items_from_proverkacheka_html(pv["data"]["html"]):
            vr = it.get("vat_rate")
            out.append({
                **it,
                "name": _clean_item_name(it.get("name")),
                "price_rub": float(it.get("price") or 0), "sum_rub": float(it.get("sum") or 0),
                "nds_sum_rub": None, "unit": "",
                "nds_label": f"НДС {vr}" if vr and vr != "Без НДС" else "НДС не облагается",
                "product_type_label": "", "payment_type_label": "",
            })
    return out


def _format_taxation(tax_type: int | None) -> str | None:
    if tax_type is None:
        return None
    if tax_type in TAXATION_RU:
        return TAXATION_RU[tax_type]
    parts = [label for bit, label in TAXATION_RU.items() if tax_type & bit]
    return ", ".join(parts) if parts else str(tax_type)


def extract_receipt_ffd_data(r: Any) -> dict[str, Any]:
    """SSOT-экстрактор всех реквизитов ФФД чека (колонка -> fallback raw_json)."""
    raw_outer = getattr(r, "raw_json", None) or {}
    raw = _unwrap_fns_receipt(raw_outer)
    raw_qr = _extract_raw_qr_string(raw_outer)
    qr_parsed = _parse_qr_string(raw_qr) if raw_qr else {}
    qr_total = qr_parsed.get("total_sum")

    def _col_or_raw(attr: str, *raw_keys: str, is_sum: bool = False):
        val = getattr(r, attr, None)
        if val is not None and val != "":
            return float(val) if is_sum else val
        for rk in raw_keys:
            rv = raw.get(rk)
            if rv is not None and rv != "":
                if is_sum:
                    conv = _smart_sum_to_rub(rv, qr_total if rk == "totalSum" else None)
                    return float(conv) if conv is not None else None
                return rv
        return None

    op_code = _parse_int(raw.get("operationType"))
    if op_code not in OPERATION_TYPE_RU:
        op_code = qr_parsed.get("operation_type") if qr_parsed.get("operation_type") in OPERATION_TYPE_RU else 1

    ver_raw = raw.get("fiscalDocumentFormatVer")
    ver_int = _parse_int(ver_raw)
    ffd_version = FFD_VERSION_MAP.get(ver_int) or (
        ver_raw.strip() if isinstance(ver_raw, str) and ver_raw.strip() in ("1.0", "1.05", "1.1", "1.2") else None
    )

    dt = getattr(r, "receipt_datetime", None) or _parse_dt(raw.get("dateTime") or raw.get("receiptDateTime")) or qr_parsed.get("receipt_datetime")
    total_sum = _col_or_raw("total_sum", "totalSum", is_sum=True)
    if total_sum is None and qr_total is not None:
        total_sum = float(qr_total)

    vat_breakdown: list[tuple[str, float]] = []
    for keys, label in VAT_TOTAL_FIELDS:
        val_raw = next((raw.get(k) for k in keys if raw.get(k) is not None), None)
        if val_raw is not None:
            amt = _smart_sum_to_rub(val_raw)
            if amt is not None and amt > 0:
                vat_breakdown.append((label, float(amt)))

    amounts_nds_by_label: dict[str, Decimal] = {}
    for _code, label, amt in _extract_amounts_nds_entries(raw):
        if amt > 0:
            amounts_nds_by_label[label] = amounts_nds_by_label.get(label, Decimal("0.00")) + amt
    existing_vat_labels = {lbl for lbl, _ in vat_breakdown}
    for label, amt in amounts_nds_by_label.items():
        if label not in existing_vat_labels:
            vat_breakdown.append((label, float(amt.quantize(Decimal("0.01")))))

    if not vat_breakdown:
        nds_sum_val = _col_or_raw("nds_sum", "ndsSum", is_sum=True)
        if nds_sum_val is not None:
            vat_breakdown.append(("Сумма НДС", nds_sum_val) if nds_sum_val > 0 else ("НДС не облагается", float(total_sum or 0.0)))

    tax_raw = getattr(r, "taxation_type", None)
    if tax_raw is None:
        tax_raw = raw.get("appliedTaxationType") if raw.get("appliedTaxationType") is not None else raw.get("taxationType")

    fd = getattr(r, "fiscal_document_number", None)
    if fd is None:
        fd = raw.get("fiscalDocumentNumber") if raw.get("fiscalDocumentNumber") is not None else qr_parsed.get("fiscal_document_number")

    credit_dec = _smart_sum_to_rub(raw.get("creditSum"))
    provision_dec = _smart_sum_to_rub(raw.get("provisionSum"))
    internet_raw = raw.get("internetSign")

    fn_raw = getattr(r, "fiscal_drive_number", None) or raw.get("fiscalDriveNumber") or raw.get("fn") or qr_parsed.get("fiscal_drive_number")
    fp_raw = getattr(r, "fiscal_sign", None) or raw.get("fiscalSign") or raw.get("fiscalDocumentSign") or raw.get("fpd") or qr_parsed.get("fiscal_sign")

    return {
        "operation_type": op_code,
        "operation_label": OPERATION_TYPE_RU.get(op_code, "Приход"),
        "ffd_version": ffd_version,
        "items": _items_for_render(r),
        "total_sum": total_sum,
        "cash_sum": _col_or_raw("cash_sum", "cashTotalSum", is_sum=True),
        "ecash_sum": _col_or_raw("ecash_sum", "ecashTotalSum", is_sum=True),
        "prepaid_sum": _col_or_raw("prepaid_sum", "prepaidSum", is_sum=True),
        "credit_sum": float(credit_dec) if credit_dec is not None else None,
        "provision_sum": float(provision_dec) if provision_dec is not None else None,
        "vat_breakdown": vat_breakdown,
        "taxation_label": _format_taxation(_parse_int(tax_raw)),
        "kkt_reg_id": _clean_str(_col_or_raw("kkt_reg_id", "kktRegId", "kktNumber"), 64),
        "fiscal_drive_number": _clean_int_str(fn_raw, 64, strip_spaces=True),
        "fiscal_document_number": _parse_int(fd),
        "fiscal_sign": _clean_int_str(fp_raw, 32, strip_spaces=True),
        "seller_name": _clean_str(_col_or_raw("seller_name", "user", "sellerName"), 500),
        "seller_inn": _clean_str(_col_or_raw("seller_inn", "userInn", "sellerInn"), 20),
        "retail_place": _clean_str(_col_or_raw("retail_place", "retailPlace"), 500),
        "retail_place_address": _clean_str(_col_or_raw("retail_place_address", "retailPlaceAddress"), 1000),
        "receipt_datetime": dt,
        "request_number": raw.get("requestNumber"),
        "shift_number": raw.get("shiftNumber"),
        "operator": _clean_str(_col_or_raw("operator", "operator"), 200),
        "operator_inn": _clean_str(_col_or_raw("operator_inn", "operatorInn"), 20),
        "fns_site": _clean_str(raw.get("fnsSite"), 200) or "www.nalog.gov.ru",
        "sender_address": _clean_str(raw.get("senderAddress") or raw.get("sellerAddress"), 300),
        "buyer_address": _clean_str(raw.get("buyerAddress") or raw.get("buyerPhoneOrAddress"), 300),
        "internet_sign": bool(internet_raw and str(internet_raw).strip() not in ("0", "false", "False")),
        "machine_number": _clean_str(raw.get("machineNumber"), 100),
        "qr_string": _build_qr_string(r),
    }
