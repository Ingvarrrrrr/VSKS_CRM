"""PDF/PNG rendering of a fiscal receipt (no DB, no HTTP).

Facade re-exporting SSOT renderers & constants from:
  - app/services/receipts_ffd.py
  - app/services/receipts_render_pdf.py
  - app/services/receipts_render_png.py
(Правило №5 < 500 строк на файл, сохранение всех исторических импортов).
"""
from app.services.receipts_ffd import (  # noqa: F401
    NDS_LABEL_RU,
    OPERATION_TYPE_RU,
    PAYMENT_TYPE_RU,
    PRODUCT_TYPE_RU,
    TAXATION_RU,
    extract_receipt_ffd_data,
)
from app.services.receipts_render_pdf import (  # noqa: F401
    _make_qr_image_buf,
    _register_cyrillic_font,
    _render_fallback_pdf,
    _render_receipt_pdf,
)
from app.services.receipts_render_png import _render_receipt_png  # noqa: F401
