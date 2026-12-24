"""PDF-рендеринг фискального чека по полному набору ФФД-реквизитов (SSOT)."""
from __future__ import annotations

from io import BytesIO
import os
import textwrap

from app.services.receipts_ffd import QR_UNAVAILABLE_MSG, extract_receipt_ffd_data

_PDF_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "C:/Windows/Fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
)
_PDF_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/tahomabd.ttf",
)


def _make_qr_image_buf(data: str) -> BytesIO:
    """Build a crisp QR-code PNG into an in-memory buffer (for ReportLab drawImage)."""
    import qrcode

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def _register_cyrillic_font() -> str:
    """Register a Cyrillic-capable TTF font. Returns the registered font name."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    try:
        if "DejaVu" in pdfmetrics.getRegisteredFontNames():
            return "DejaVu"
    except Exception:
        pass

    reg_path = next((p for p in _PDF_FONT_CANDIDATES if os.path.exists(p)), None)
    bold_path = next((p for p in _PDF_BOLD_CANDIDATES if os.path.exists(p)), reg_path)
    if reg_path:
        try:
            pdfmetrics.registerFont(TTFont("DejaVu", reg_path))
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", bold_path or reg_path))
            return "DejaVu"
        except Exception:
            pass
    return "Helvetica"


def _render_fallback_pdf(r) -> bytes:
    """Minimal PDF when raw_json is missing or rendering threw."""
    from reportlab.lib.pagesizes import A6
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    font_name = _register_cyrillic_font()
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A6)
    c.setFont(font_name, 10)
    _, h = A6
    c.drawString(8 * mm, h - 12 * mm, f"Чек #{getattr(r, 'id', '?')} — данные недоступны")
    if getattr(r, "fiscal_drive_number", None):
        c.drawString(8 * mm, h - 20 * mm, f"ФН: {r.fiscal_drive_number}")
    if getattr(r, "fiscal_document_number", None):
        c.drawString(8 * mm, h - 26 * mm, f"ФД: {r.fiscal_document_number}")
    c.showPage()
    c.save()
    return buf.getvalue()


def _render_receipt_pdf(r) -> bytes:
    """Render a fiscal receipt as dynamic-height A5-width PDF with full FFD fields."""
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    font_name = _register_cyrillic_font()
    bold_name = "DejaVu-Bold" if font_name == "DejaVu" else "Helvetica-Bold"
    ffd = extract_receipt_ffd_data(r)
    items_data = ffd["items"]

    width = 148 * mm
    margin_l = 6 * mm
    margin_r = width - 6 * mm

    ops: list[tuple] = []
    cur_offset = 0.0  # downward mm offset from top padding

    def add_line(s: str, size: float = 8.5, bold: bool = False, x: float | None = None, dy: float = 4.3):
        nonlocal cur_offset
        ops.append(("text", cur_offset, str(s), size, bold, x if x is not None else margin_l))
        cur_offset += dy * mm

    def add_wrapped(prefix: str, val: str | None, size: float = 8.5, bold: bool = False, wrap_w: int = 62, dy: float = 4.3):
        if val is None or str(val).strip() == "":
            return
        full = f"{prefix}{val}" if prefix else str(val)
        for part in (textwrap.wrap(full, width=wrap_w) or [full]):
            add_line(part, size=size, bold=bold, dy=dy)

    def add_center(s: str, size: float = 9, bold: bool = False, dy: float = 4.8):
        nonlocal cur_offset
        ops.append(("center", cur_offset, str(s), size, bold))
        cur_offset += dy * mm

    def add_lr(label: str, value: str, size: float = 8.5, bold: bool = False, dy: float = 4.4):
        nonlocal cur_offset
        ops.append(("lr", cur_offset, str(label), str(value), size, bold))
        cur_offset += dy * mm

    def add_hr():
        nonlocal cur_offset
        ops.append(("hr", cur_offset))
        cur_offset += 3.2 * mm

    # ── Seller & Place Header ──────────────────────────────────────────────
    if ffd["seller_name"]:
        add_wrapped("", ffd["seller_name"], size=9.5, bold=True, wrap_w=56, dy=4.6)
    if ffd["seller_inn"]:
        add_line(f"ИНН: {ffd['seller_inn']}")
    if ffd["retail_place"]:
        add_wrapped("Место расчёта: ", ffd["retail_place"], wrap_w=64)
    if ffd["retail_place_address"]:
        add_wrapped("Адрес расчёта: ", ffd["retail_place_address"], wrap_w=64)
    if any((ffd["seller_name"], ffd["seller_inn"], ffd["retail_place"], ffd["retail_place_address"])):
        cur_offset += 1 * mm
        add_hr()

    # ── Operation Header ───────────────────────────────────────────────────
    add_center(f"КАССОВЫЙ ЧЕК / {ffd['operation_label'].upper()}", size=11.5, bold=True, dy=5.4)
    if ffd["ffd_version"]:
        add_center(f"версия ФФД {ffd['ffd_version']}", size=8.5, dy=4.4)
    add_hr()

    # ── Shift / Check / Date / Cashier ─────────────────────────────────────
    if ffd["receipt_datetime"]:
        dt = ffd["receipt_datetime"]
        try:
            fmt = "%d.%m.%Y %H:%M:%S" if getattr(dt, "second", 0) else "%d.%m.%Y %H:%M"
            add_line(f"Дата и время: {dt.strftime(fmt)}")
        except Exception:
            add_line(f"Дата и время: {dt}")
    if ffd["request_number"] is not None:
        add_line(f"Чек № {ffd['request_number']}")
    if ffd["shift_number"] is not None:
        add_line(f"Смена № {ffd['shift_number']}")
    if ffd["operator"]:
        add_wrapped("Кассир: ", ffd["operator"], wrap_w=64)
    if ffd["operator_inn"]:
        add_line(f"ИНН кассира: {ffd['operator_inn']}")
    if any((
        ffd["receipt_datetime"],
        ffd["request_number"] is not None,
        ffd["shift_number"] is not None,
        ffd["operator"],
        ffd["operator_inn"],
    )):
        cur_offset += 1 * mm
        add_hr()

    # ── Items table ────────────────────────────────────────────────────────
    ops.append(("items_head", cur_offset))
    cur_offset += 4.8 * mm

    if not items_data:
        add_line("(позиции не указаны)", size=8, dy=4.5)

    for idx, it in enumerate(items_data, start=1):
        name = str(it.get("name") or "").strip()
        wrapped = textwrap.wrap(name, width=38) or [""]
        qty = float(it.get("quantity") or 1)
        unit = str(it.get("unit") or "").strip()
        qty_str = f"{qty:g} {unit}".strip() if unit else f"{qty:g}"
        price = float(it.get("price_rub") or 0)
        sm = float(it.get("sum_rub") or 0)

        ops.append(("item_row", cur_offset, str(idx), wrapped[0][:38], f"{price:.2f}", qty_str, f"{sm:.2f}"))
        cur_offset += 4.3 * mm

        for cont in wrapped[1:]:
            add_line(cont[:38], size=8, x=margin_l + 6 * mm, dy=3.9)

        add_line(f"   {it.get('nds_label') or 'НДС не облагается'}", size=7, dy=3.7)
        nds_sum_rub = it.get("nds_sum_rub")
        if nds_sum_rub is not None and nds_sum_rub > 0:
            add_lr("   сумма НДС за товар", f"{nds_sum_rub:.2f}", size=7, dy=3.7)
        if it.get("product_type_label"):
            add_line(f"   {it['product_type_label']}", size=7, dy=3.7)
        if it.get("payment_type_label"):
            add_line(f"   {it['payment_type_label']}", size=7, dy=3.7)
        cur_offset += 1.2 * mm

    add_hr()

    # ── Totals & Payments & VAT breakdown ──────────────────────────────────
    if ffd["total_sum"] is not None:
        add_lr("ИТОГО:", f"{ffd['total_sum']:.2f}", size=12, bold=True, dy=5.8)
    for label, key in (
        ("Наличными", "cash_sum"),
        ("Безналичными", "ecash_sum"),
        ("Предоплата (аванс)", "prepaid_sum"),
        ("Постоплата (кредит)", "credit_sum"),
        ("Встречное предоставление", "provision_sum"),
    ):
        val = ffd.get(key)
        if val is not None and val > 0:
            add_lr(label, f"{val:.2f}")

    for vat_label, vat_amount in ffd["vat_breakdown"]:
        add_lr(vat_label, f"{vat_amount:.2f}")

    add_hr()

    # ── Fiscal & Extra FFD Requisites ──────────────────────────────────────
    if ffd["taxation_label"]:
        add_line(f"СНО: {ffd['taxation_label']}")
    if ffd["kkt_reg_id"]:
        add_line(f"РЕГ. НОМЕР ККТ: {ffd['kkt_reg_id']}")
    if ffd["fiscal_drive_number"]:
        add_line(f"ФН: {ffd['fiscal_drive_number']}")
    if ffd["fiscal_document_number"] is not None:
        add_line(f"ФД: {ffd['fiscal_document_number']}")
    if ffd["fiscal_sign"]:
        add_line(f"ФПД: {ffd['fiscal_sign']}")
    if ffd["fns_site"]:
        add_wrapped("Сайт ФНС: ", ffd["fns_site"], wrap_w=64)
    if ffd["sender_address"]:
        add_wrapped("Эл. адрес отправителя: ", ffd["sender_address"], wrap_w=64)
    if ffd["buyer_address"]:
        add_wrapped("Покупатель: ", ffd["buyer_address"], wrap_w=64)
    if ffd["internet_sign"]:
        add_line("Признак расчёта в «Интернет»: Да")
    if ffd["machine_number"]:
        add_line(f"Номер автомата: {ffd['machine_number']}")

    cur_offset += 3 * mm
    qr_str = ffd["qr_string"]
    qr_size = 44 * mm
    if qr_str:
        ops.append(("qr", cur_offset, qr_str, qr_size))
        cur_offset += qr_size + 4 * mm
    else:
        ops.append(("qr_missing", cur_offset))
        cur_offset += 14 * mm

    top_pad = 8 * mm
    bottom_pad = 6 * mm
    height = top_pad + cur_offset + bottom_pad

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(width, height))

    def _font(size: float, bold: bool):
        c.setFont(bold_name if bold else font_name, size)

    for op in ops:
        kind = op[0]
        y = height - top_pad - op[1]
        if kind == "text":
            _, _, txt, size, bold, x = op
            _font(size, bold)
            c.drawString(x, y, txt)
        elif kind == "center":
            _, _, txt, size, bold = op
            _font(size, bold)
            tw = c.stringWidth(txt, bold_name if bold else font_name, size)
            c.drawString((width - tw) / 2, y, txt)
        elif kind == "lr":
            _, _, label, val, size, bold = op
            _font(size, bold)
            c.drawString(margin_l, y, label)
            vw = c.stringWidth(val, bold_name if bold else font_name, size)
            c.drawString(margin_r - vw, y, val)
        elif kind == "hr":
            c.setDash(2, 2)
            c.setLineWidth(0.4)
            c.line(margin_l, y, margin_r, y)
            c.setDash()
        elif kind == "items_head":
            _font(8, True)
            c.drawString(margin_l, y, "№")
            c.drawString(margin_l + 6 * mm, y, "Название")
            c.drawRightString(margin_l + 92 * mm, y, "Цена")
            c.drawRightString(margin_l + 114 * mm, y, "Кол.")
            c.drawRightString(margin_r, y, "Сумма")
        elif kind == "item_row":
            _, _, num, nm, pr, qt, sm = op
            _font(8, False)
            c.drawString(margin_l, y, num)
            c.drawString(margin_l + 6 * mm, y, nm)
            c.drawRightString(margin_l + 92 * mm, y, pr)
            c.drawRightString(margin_l + 114 * mm, y, qt)
            c.drawRightString(margin_r, y, sm)
        elif kind == "qr":
            _, _, qstr, qsz = op
            qr_buf = _make_qr_image_buf(qstr)
            c.drawImage(ImageReader(qr_buf), (width - qsz) / 2, y - qsz + 3 * mm, width=qsz, height=qsz)
        elif kind == "qr_missing":
            c.setLineWidth(0.6)
            c.rect(margin_l, y - 9 * mm, margin_r - margin_l, 10 * mm)
            _font(8, False)
            tw = c.stringWidth(QR_UNAVAILABLE_MSG, font_name, 8)
            c.drawString((width - tw) / 2, y - 5.5 * mm, QR_UNAVAILABLE_MSG)

    c.showPage()
    c.save()
    return buf.getvalue()
