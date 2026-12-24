"""PNG-рендеринг фискального чека по полному набору ФФД-реквизитов (SSOT)."""
from __future__ import annotations

from io import BytesIO
import os
import textwrap

from app.services.receipts_ffd import QR_UNAVAILABLE_MSG, extract_receipt_ffd_data

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "C:/Windows/Fonts/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
)
_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/tahomabd.ttf",
)


def _load_fonts():
    from PIL import ImageFont

    font_path = next((p for p in _FONT_CANDIDATES if os.path.exists(p)), None)
    bold_path = next((p for p in _BOLD_CANDIDATES if os.path.exists(p)), font_path)

    def _f(size: int, bold: bool = False):
        path = bold_path if bold else font_path
        try:
            return ImageFont.truetype(path, size) if path else ImageFont.load_default()
        except Exception:
            return ImageFont.load_default()

    return {
        "title": _f(20, bold=True),
        "sub": _f(13),
        "op": _f(15, bold=True),
        "head": _f(12, bold=True),
        "txt": _f(12),
        "small": _f(11),
        "total": _f(19, bold=True),
        "line": _f(13),
    }


def _make_qr_pil(qr_str: str):
    from PIL import Image
    import qrcode

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=4,
    )
    qr.add_data(qr_str)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if qr_img.width < 220:
        scale = max(2, (220 + qr_img.width - 1) // qr_img.width)
        qr_img = qr_img.resize(
            (qr_img.width * scale, qr_img.height * scale),
            Image.Resampling.NEAREST,
        )
    elif qr_img.width > 320:
        qr_img = qr_img.resize((260, 260), Image.Resampling.NEAREST)
    return qr_img


def _render_receipt_png(r) -> bytes:
    """Render a fiscal receipt as PNG (Pillow) with full FFD fields and crisp QR."""
    from PIL import Image, ImageDraw

    ffd = extract_receipt_ffd_data(r)
    fonts = _load_fonts()
    items_data = ffd["items"]

    width = 600
    margin_l = 20
    margin_r = width - 20
    line_h = 18

    # Generous buffer height; cropped tightly to final_y at the end.
    max_h = 900 + len(items_data) * 180 + len(ffd["vat_breakdown"]) * 24 + 400
    img = Image.new("RGB", (width, max_h), "white")
    d = ImageDraw.Draw(img)
    state = {"y": 18}

    def hr():
        x = margin_l
        while x < margin_r:
            d.line([(x, state["y"]), (min(x + 4, margin_r), state["y"])], fill="black", width=1)
            x += 8
        state["y"] += 10

    def draw_text(s: str, font=fonts["txt"], x: int | None = None, dy: int = line_h):
        d.text((x if x is not None else margin_l, state["y"]), str(s), font=font, fill="black")
        state["y"] += dy

    def draw_wrapped(prefix: str, value: str | None, font=fonts["line"], wrap_w: int = 58, dy: int = line_h):
        if value is None or str(value).strip() == "":
            return
        full = f"{prefix}{value}" if prefix else str(value)
        for part in (textwrap.wrap(full, width=wrap_w) or [full]):
            draw_text(part, font=font, dy=dy)

    def draw_center(s: str, font=fonts["txt"], dy: int = line_h):
        try:
            tw = d.textlength(str(s), font=font)
        except Exception:
            tw = len(str(s)) * 7
        d.text(((width - tw) / 2, state["y"]), str(s), font=font, fill="black")
        state["y"] += dy

    def draw_lr(label: str, value: str, font=fonts["line"], value_font=None, dy: int = line_h):
        vfont = value_font or font
        d.text((margin_l, state["y"]), str(label), font=font, fill="black")
        try:
            vw = d.textlength(str(value), font=vfont)
        except Exception:
            vw = len(str(value)) * 7
        d.text((margin_r - vw, state["y"]), str(value), font=vfont, fill="black")
        state["y"] += dy

    def draw_right_at(x_right: int, s: str, font=fonts["txt"]):
        try:
            tw = d.textlength(str(s), font=font)
        except Exception:
            tw = len(str(s)) * 7
        d.text((x_right - tw, state["y"]), str(s), font=font, fill="black")

    # ── Seller & Place Header ──────────────────────────────────────────────
    if ffd["seller_name"]:
        draw_wrapped("", ffd["seller_name"], font=fonts["head"], wrap_w=54, dy=18)
    if ffd["seller_inn"]:
        draw_text(f"ИНН: {ffd['seller_inn']}", font=fonts["line"])
    if ffd["retail_place"]:
        draw_wrapped("Место расчёта: ", ffd["retail_place"], wrap_w=58)
    if ffd["retail_place_address"]:
        draw_wrapped("Адрес расчёта: ", ffd["retail_place_address"], wrap_w=58)
    if any((ffd["seller_name"], ffd["seller_inn"], ffd["retail_place"], ffd["retail_place_address"])):
        state["y"] += 4
        hr()

    # ── Operation Header ───────────────────────────────────────────────────
    draw_center(f"КАССОВЫЙ ЧЕК / {ffd['operation_label'].upper()}", fonts["op"], dy=24)
    if ffd["ffd_version"]:
        draw_center(f"версия ФФД {ffd['ffd_version']}", fonts["sub"], dy=20)
    state["y"] += 2
    hr()

    # ── Shift / Check / Date / Cashier ─────────────────────────────────────
    if ffd["receipt_datetime"]:
        dt = ffd["receipt_datetime"]
        try:
            fmt = "%d.%m.%Y %H:%M:%S" if getattr(dt, "second", 0) else "%d.%m.%Y %H:%M"
            draw_text(f"Дата и время: {dt.strftime(fmt)}", font=fonts["line"])
        except Exception:
            draw_text(f"Дата и время: {dt}", font=fonts["line"])
    if ffd["request_number"] is not None:
        draw_text(f"Чек № {ffd['request_number']}", font=fonts["line"])
    if ffd["shift_number"] is not None:
        draw_text(f"Смена № {ffd['shift_number']}", font=fonts["line"])
    if ffd["operator"]:
        draw_wrapped("Кассир: ", ffd["operator"], wrap_w=58)
    if ffd["operator_inn"]:
        draw_text(f"ИНН кассира: {ffd['operator_inn']}", font=fonts["line"])
    if any((
        ffd["receipt_datetime"],
        ffd["request_number"] is not None,
        ffd["shift_number"] is not None,
        ffd["operator"],
        ffd["operator_inn"],
    )):
        state["y"] += 2
        hr()

    # ── Items table ────────────────────────────────────────────────────────
    d.text((margin_l, state["y"]), "№", font=fonts["head"], fill="black")
    d.text((margin_l + 26, state["y"]), "Название", font=fonts["head"], fill="black")
    draw_right_at(margin_l + 390, "Цена", fonts["head"])
    draw_right_at(margin_l + 475, "Кол.", fonts["head"])
    draw_right_at(margin_r, "Сумма", fonts["head"])
    state["y"] += line_h + 4

    if not items_data:
        draw_text("(позиции не указаны)", fonts["small"])

    for idx, it in enumerate(items_data, start=1):
        name = str(it.get("name") or "").strip()
        wrapped = textwrap.wrap(name, width=36) or [""]
        qty = float(it.get("quantity") or 1)
        unit = str(it.get("unit") or "").strip()
        qty_str = f"{qty:g} {unit}".strip() if unit else f"{qty:g}"
        price = float(it.get("price_rub") or 0)
        sm = float(it.get("sum_rub") or 0)

        d.text((margin_l, state["y"]), str(idx), font=fonts["txt"], fill="black")
        d.text((margin_l + 26, state["y"]), wrapped[0][:36], font=fonts["txt"], fill="black")
        draw_right_at(margin_l + 390, f"{price:.2f}", fonts["txt"])
        draw_right_at(margin_l + 475, qty_str, fonts["txt"])
        draw_right_at(margin_r, f"{sm:.2f}", fonts["txt"])
        state["y"] += line_h

        for cont in wrapped[1:]:
            d.text((margin_l + 26, state["y"]), cont[:36], font=fonts["txt"], fill="black")
            state["y"] += line_h

        draw_text(f"   {it.get('nds_label') or 'НДС не облагается'}", fonts["small"])
        nds_sum_rub = it.get("nds_sum_rub")
        if nds_sum_rub is not None and nds_sum_rub > 0:
            draw_lr("   сумма НДС за товар", f"{nds_sum_rub:.2f}", fonts["small"])
        if it.get("product_type_label"):
            draw_text(f"   {it['product_type_label']}", fonts["small"])
        if it.get("payment_type_label"):
            draw_text(f"   {it['payment_type_label']}", fonts["small"])
        state["y"] += 4

    hr()

    # ── Totals & Payments & VAT breakdown ──────────────────────────────────
    if ffd["total_sum"] is not None:
        draw_lr("ИТОГО:", f"{ffd['total_sum']:.2f}", fonts["total"], fonts["total"], dy=28)
    for label, key in (
        ("Наличными", "cash_sum"),
        ("Безналичными", "ecash_sum"),
        ("Предоплата (аванс)", "prepaid_sum"),
        ("Постоплата (кредит)", "credit_sum"),
        ("Встречное предоставление", "provision_sum"),
    ):
        val = ffd.get(key)
        if val is not None and val > 0:
            draw_lr(label, f"{val:.2f}", fonts["line"])

    for vat_label, vat_amount in ffd["vat_breakdown"]:
        draw_lr(vat_label, f"{vat_amount:.2f}", fonts["line"])

    hr()

    # ── Fiscal & Extra FFD Requisites ──────────────────────────────────────
    if ffd["taxation_label"]:
        draw_text(f"СНО: {ffd['taxation_label']}", fonts["line"])
    if ffd["kkt_reg_id"]:
        draw_text(f"РЕГ. НОМЕР ККТ: {ffd['kkt_reg_id']}", fonts["line"])
    if ffd["fiscal_drive_number"]:
        draw_text(f"ФН: {ffd['fiscal_drive_number']}", fonts["line"])
    if ffd["fiscal_document_number"] is not None:
        draw_text(f"ФД: {ffd['fiscal_document_number']}", fonts["line"])
    if ffd["fiscal_sign"]:
        draw_text(f"ФПД: {ffd['fiscal_sign']}", fonts["line"])
    if ffd["fns_site"]:
        draw_wrapped("Сайт ФНС: ", ffd["fns_site"], wrap_w=58)
    if ffd["sender_address"]:
        draw_wrapped("Эл. адрес отправителя: ", ffd["sender_address"], wrap_w=58)
    if ffd["buyer_address"]:
        draw_wrapped("Покупатель: ", ffd["buyer_address"], wrap_w=58)
    if ffd["internet_sign"]:
        draw_text("Признак расчёта в «Интернет»: Да", fonts["line"])
    if ffd["machine_number"]:
        draw_text(f"Номер автомата: {ffd['machine_number']}", fonts["line"])

    state["y"] += 12

    # ── QR code ────────────────────────────────────────────────────────────
    qr_str = ffd["qr_string"]
    if qr_str:
        qr_img = _make_qr_pil(qr_str)
        if state["y"] + qr_img.height + 24 > img.height:
            expanded = Image.new("RGB", (width, state["y"] + qr_img.height + 24), "white")
            expanded.paste(img, (0, 0))
            img = expanded
        img.paste(qr_img, ((width - qr_img.width) // 2, state["y"]))
        state["y"] += qr_img.height + 12
    else:
        box_h = 46
        d.rectangle([(margin_l, state["y"]), (margin_r, state["y"] + box_h)], outline="black", width=1)
        state["y"] += 14
        draw_center(QR_UNAVAILABLE_MSG, fonts["small"], dy=22)
        state["y"] += 14

    final_h = min(img.height, max(200, state["y"] + 12))
    img = img.crop((0, 0, width, final_h))

    out = BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()
