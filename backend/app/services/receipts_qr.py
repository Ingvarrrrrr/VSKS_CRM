"""Разбор и валидация/генерация строки QR-кода ФНС (SSOT)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from typing import Any


def _parse_qr_string_with_helpers(
    qr: str,
    *,
    parse_dt,
    parse_int,
    clean_int_str,
) -> dict:
    """Parse QR string `t=...&s=...&fn=...&i=...&fp=...&n=...` -> dict."""
    s_raw = (qr or "").strip()
    if "?" in s_raw and "t=" in s_raw:
        s_raw = s_raw.split("?", 1)[1]
    parts: dict[str, str] = {}
    for chunk in s_raw.split("&"):
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            parts[k.strip()] = v.strip()

    dt = parse_dt(parts.get("t")) if "t" in parts else None
    total = None
    if "s" in parts:
        try:
            total = Decimal(parts["s"].replace(",", "."))
        except Exception:
            total = None

    return {
        "fiscal_drive_number": clean_int_str(parts.get("fn"), 64, strip_spaces=True),
        "fiscal_document_number": parse_int(parts.get("i")),
        "fiscal_sign": clean_int_str(parts.get("fp"), 32, strip_spaces=True),
        "receipt_datetime": dt,
        "total_sum": total,
        "operation_type": parse_int(parts.get("n")),
        "_raw_parts": parts,
    }


def _validate_and_format_qr_params(
    t_str: str | None,
    s_val: Any,
    fn_val: Any,
    i_val: Any,
    fp_val: Any,
    n_val: Any,
    *,
    parse_int,
    clean_int_str,
) -> str:
    if not t_str or not re.fullmatch(r"\d{8}T\d{4}(?:\d{2})?", t_str):
        return ""
    if s_val is None or s_val == "":
        return ""
    try:
        s_dec = Decimal(str(s_val).replace(",", ".").strip()).quantize(Decimal("0.01"))
        if s_dec < 0:
            return ""
        s_str = f"{s_dec:.2f}"
    except (InvalidOperation, ValueError):
        return ""

    fn_str = clean_int_str(fn_val, 32, strip_spaces=True) or ""
    if not re.fullmatch(r"\d{16}", fn_str):
        return ""

    i_int = parse_int(i_val)
    if i_int is None or i_int <= 0:
        return ""

    fp_str = clean_int_str(fp_val, 32, strip_spaces=True) or ""
    if not re.fullmatch(r"\d+", fp_str):
        return ""

    n_int = parse_int(n_val)
    if n_int not in (1, 2, 3, 4):
        return ""

    return f"t={t_str}&s={s_str}&fn={fn_str}&i={i_int}&fp={fp_str}&n={n_int}"


def _build_qr_string_with_helpers(
    r: Any,
    *,
    unwrap_fns_receipt,
    extract_raw_qr_string,
    parse_qr_string,
    parse_dt,
    parse_int,
    clean_int_str,
    smart_sum_to_rub,
) -> str:
    """Сформировать валидную QR-строку ФНС из raw_json['qr']/колонок/raw_json."""
    raw_outer = getattr(r, "raw_json", None) or {}
    raw = unwrap_fns_receipt(raw_outer)
    raw_qr = extract_raw_qr_string(raw_outer)
    qr_parsed = parse_qr_string(raw_qr) if raw_qr else {}
    raw_parts = qr_parsed.get("_raw_parts") or {}

    if raw_qr and all(raw_parts.get(k) for k in ("t", "s", "fn", "i", "fp", "n")):
        normalized = _validate_and_format_qr_params(
            raw_parts.get("t"), raw_parts.get("s"), raw_parts.get("fn"),
            raw_parts.get("i"), raw_parts.get("fp"), raw_parts.get("n"),
            parse_int=parse_int, clean_int_str=clean_int_str,
        )
        if normalized:
            return normalized

    dt = getattr(r, "receipt_datetime", None) or parse_dt(raw.get("dateTime") or raw.get("receiptDateTime")) or qr_parsed.get("receipt_datetime")
    t_str = None
    if dt:
        try:
            t_str = dt.strftime("%Y%m%dT%H%M%S") if getattr(dt, "second", 0) else dt.strftime("%Y%m%dT%H%M")
        except Exception:
            t_str = None
    elif raw_parts.get("t"):
        t_str = raw_parts.get("t")

    total_sum = getattr(r, "total_sum", None)
    if total_sum is None and raw.get("totalSum") is not None:
        total_sum = smart_sum_to_rub(raw.get("totalSum"), qr_parsed.get("total_sum"))
    if total_sum is None:
        total_sum = qr_parsed.get("total_sum")

    fn = getattr(r, "fiscal_drive_number", None) or raw.get("fiscalDriveNumber") or raw.get("fn") or qr_parsed.get("fiscal_drive_number")
    fd = getattr(r, "fiscal_document_number", None)
    if fd is None:
        fd = raw.get("fiscalDocumentNumber") if raw.get("fiscalDocumentNumber") is not None else raw.get("fd")
    if fd is None:
        fd = qr_parsed.get("fiscal_document_number")

    fp = (
        getattr(r, "fiscal_sign", None)
        or raw.get("fiscalSign")
        or raw.get("fiscalDocumentSign")
        or raw.get("fpd")
        or qr_parsed.get("fiscal_sign")
    )
    op = parse_int(raw.get("operationType"))
    if op is None:
        op = qr_parsed.get("operation_type")
    if op not in (1, 2, 3, 4):
        op = 1

    return _validate_and_format_qr_params(
        t_str, total_sum, fn, fd, fp, op, parse_int=parse_int, clean_int_str=clean_int_str
    )
