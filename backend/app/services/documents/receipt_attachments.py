"""Единый сборщик изображений чеков для служебной записки авансового отчёта.

ПРАВИЛО №6 (SSOT): собирает PNG-превью из ДВУХ источников без дублирования:
  1. Распознанные/ручные чеки из `purchase_receipts` (`_render_receipt_png`).
  2. Прикреплённые файлы чеков из `purchase_files` (`file_type` in
     `('receipt', 'receipt_scan')`, `is_active` не False) — фото, скриншоты,
     сканы (с учётом EXIF-поворота и ограничением размера) и PDF (постраничный
     рендер через PyMuPDF `fitz`, с откатом на `pdf2image` если `fitz` не
     установлен).

Файлы, уже связанные с отрендеренными `PurchaseReceipt` через
`p.acceptance_docs[i].file_id` (при совпадении `receipt_id`) или по SHA-256
отрендеренного PNG, исключаются, чтобы не задвоить ФНС-чеки в .docx.
"""
from __future__ import annotations

import hashlib
import logging
import os
import tempfile
from typing import Iterable

from PIL import Image, ImageOps
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_receipt import PurchaseReceipt
from app.services.receipt_sync import is_check_png_filename
from app.services.receipts_render import _render_receipt_png

logger = logging.getLogger(__name__)

RECEIPT_FILE_TYPES: tuple[str, ...] = ("receipt", "receipt_scan")
IMAGE_EXTENSIONS: frozenset[str] = frozenset({
    ".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp",
    ".tif", ".tiff", ".jtif", ".gif", ".heic", ".heif",
})
MAX_IMAGE_DIM = 1600
PDF_RENDER_DPI = 150
PDF_MAX_PAGES = 10


def _register_heif_best_effort() -> None:
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except Exception:
        pass


def _file_ext(pf: PurchaseFile) -> str:
    candidate = getattr(pf, "filename", None) or getattr(pf, "original_name", None) or getattr(pf, "filepath", None) or ""
    return os.path.splitext(candidate)[1].lower()


def _is_image_file(pf: PurchaseFile) -> bool:
    mime = (getattr(pf, "mime_type", None) or "").lower().strip()
    if mime.startswith("image/"):
        return True
    return _file_ext(pf) in IMAGE_EXTENSIONS


def _is_pdf_file(pf: PurchaseFile) -> bool:
    mime = (getattr(pf, "mime_type", None) or "").lower().strip()
    if mime == "application/pdf":
        return True
    return _file_ext(pf) == ".pdf"


def _linked_receipt_file_ids(
    p: Purchase,
    receipts: Iterable[PurchaseReceipt],
    rendered_receipt_ids: set[int],
) -> set[int]:
    """Вернуть file_id записей acceptance_docs / PurchaseReceipt, связанных с живыми чеками."""
    excluded: set[int] = set()
    live_ids: set[int] = set(rendered_receipt_ids)
    for r in receipts:
        rid = getattr(r, "id", None)
        if rid is not None:
            live_ids.add(int(rid))
        rfid = getattr(r, "file_id", None)
        if rfid is not None:
            try:
                excluded.add(int(rfid))
            except (TypeError, ValueError):
                pass
    docs = getattr(p, "acceptance_docs", None) or []
    if not isinstance(docs, list):
        return excluded
    for ad in docs:
        if not isinstance(ad, dict):
            continue
        rcpt_id = ad.get("receipt_id")
        file_id = ad.get("file_id")
        if rcpt_id in live_ids and file_id is not None:
            try:
                excluded.add(int(file_id))
            except (TypeError, ValueError):
                pass
    return excluded


def _save_pil_image_to_temp_png(img: Image.Image) -> str:
    """Нормализовать ориентацию (EXIF), цветовую модель и размер, сохранить во временный PNG."""
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, "white")
        bg.paste(rgba, mask=rgba.split()[3])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")

    if max(img.size) > MAX_IMAGE_DIM:
        img = img.copy()
        img.thumbnail((MAX_IMAGE_DIM, MAX_IMAGE_DIM), Image.Resampling.LANCZOS)

    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    try:
        img.save(tmp.name, format="PNG", optimize=True)
    finally:
        tmp.close()
    return tmp.name


def render_image_file_to_png_paths(filepath: str, max_frames: int = PDF_MAX_PAGES) -> list[str]:
    """Открыть файл-изображение (включая многостраничные TIFF и HEIC) и вернуть пути PNG."""
    _register_heif_best_effort()
    paths: list[str] = []
    with Image.open(filepath) as img:
        n_frames = min(int(getattr(img, "n_frames", 1) or 1), max_frames)
        for frame_idx in range(n_frames):
            if n_frames > 1:
                img.seek(frame_idx)
            paths.append(_save_pil_image_to_temp_png(img))
    return paths


def render_pdf_file_to_png_paths(filepath: str, max_pages: int = PDF_MAX_PAGES) -> list[str]:
    """Отрендерить страницы PDF (до max_pages) во временные PNG-файлы."""
    paths: list[str] = []
    try:
        import fitz  # PyMuPDF
        with fitz.open(filepath) as doc:
            page_count = min(len(doc), max_pages)
            for idx in range(page_count):
                page = doc[idx]
                pix = page.get_pixmap(dpi=PDF_RENDER_DPI, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                try:
                    paths.append(_save_pil_image_to_temp_png(img))
                finally:
                    img.close()
        return paths
    except ImportError:
        pass

    # Fallback: pdf2image (poppler)
    from app.utils.pdf_ocr import iter_pdf_page_images
    with open(filepath, "rb") as fh:
        pdf_bytes = fh.read()
    for img in iter_pdf_page_images(pdf_bytes, dpi=PDF_RENDER_DPI, max_pages=max_pages):
        paths.append(_save_pil_image_to_temp_png(img))
    return paths


def _write_png_bytes_to_temp(png_bytes: bytes) -> str:
    tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    try:
        tmp.write(png_bytes)
    finally:
        tmp.close()
    return tmp.name


def _receipt_dedup_key(r: PurchaseReceipt):
    fn = str(getattr(r, "fiscal_drive_number", None) or "").strip()
    fd = str(getattr(r, "fiscal_document_number", None) or "").strip()
    fp = str(getattr(r, "fiscal_sign", None) or "").strip()
    if fn and fd and fp:
        return ("triple", fn, fd, fp)
    if fd:
        inn = str(getattr(r, "seller_inn", None) or "").strip()
        total = getattr(r, "total_sum", None)
        return ("fd", fd, inn, str(total) if total is not None else "")
    return None


def collect_receipt_png_paths_sync(
    p: Purchase,
    receipts: Iterable[PurchaseReceipt],
    receipt_files: Iterable[PurchaseFile],
) -> list[str]:
    """Синхронное ядро сбора PNG для чеков + прикреплённых файлов чеков (удобно для unit-тестов)."""
    png_paths: list[str] = []
    receipts_list = list(receipts or [])
    seen_receipt_ids: set[int] = set()
    seen_receipt_keys: set[tuple] = set()
    rendered_receipt_ids: set[int] = set()
    rendered_hashes: set[str] = set()

    for r in receipts_list:
        rid = getattr(r, "id", None)
        if rid is not None and int(rid) in seen_receipt_ids:
            continue
        rkey = _receipt_dedup_key(r)
        if rkey is not None and rkey in seen_receipt_keys:
            continue
        if rid is not None:
            seen_receipt_ids.add(int(rid))
        if rkey is not None:
            seen_receipt_keys.add(rkey)
        try:
            png_bytes = _render_receipt_png(r)
            png_paths.append(_write_png_bytes_to_temp(png_bytes))
            if rid is not None:
                rendered_receipt_ids.add(int(rid))
            rendered_hashes.add(hashlib.sha256(png_bytes).hexdigest())
        except Exception as exc:
            logger.warning("render receipt %s skipped: %s", getattr(r, "id", "?"), exc)

    excluded_file_ids = _linked_receipt_file_ids(p, receipts_list, rendered_receipt_ids)
    seen_file_ids: set[int] = set()
    seen_filepaths: set[str] = set()

    for pf in receipt_files:
        pf_id = getattr(pf, "id", None)
        if pf_id is not None:
            int_pf_id = int(pf_id)
            if int_pf_id in excluded_file_ids or int_pf_id in seen_file_ids:
                continue
            seen_file_ids.add(int_pf_id)

        pf_file_type = getattr(pf, "file_type", None)
        if pf_file_type is not None and pf_file_type not in RECEIPT_FILE_TYPES:
            continue

        # Системные check_*.png никогда не добираются вторым кругом из purchase_files:
        # живые чеки уже отрендерены из purchase_receipts, а осиротевшие check_*.png
        # (не связанные с живым PurchaseReceipt) в служебку попадать не должны.
        pf_name = getattr(pf, "filename", None) or getattr(pf, "filepath", None)
        if is_check_png_filename(pf_name):
            continue

        content_hash = getattr(pf, "content_hash", None)
        if content_hash and content_hash in rendered_hashes:
            continue

        filepath = getattr(pf, "filepath", None) or ""
        if not filepath or not os.path.exists(filepath):
            logger.warning("receipt file %s missing on disk: %s", pf_id, filepath)
            continue
        norm_fp = os.path.normpath(filepath)
        if norm_fp in seen_filepaths:
            continue
        seen_filepaths.add(norm_fp)
        if content_hash:
            rendered_hashes.add(content_hash)

        try:
            if _is_image_file(pf):
                png_paths.extend(render_image_file_to_png_paths(filepath))
            elif _is_pdf_file(pf):
                png_paths.extend(render_pdf_file_to_png_paths(filepath))
            else:
                logger.info(
                    "receipt file %s (%s) skipped: unsupported format for docx image embedding",
                    pf_id, getattr(pf, "mime_type", None) or getattr(pf, "filename", None),
                )
        except Exception as exc:
            logger.warning("render receipt file %s (%s) skipped: %s", pf_id, filepath, exc)

    return png_paths


async def collect_purchase_receipts_and_pngs(
    p: Purchase,
    db: AsyncSession,
) -> tuple[list[PurchaseReceipt], list[str]]:
    """Загрузить PurchaseReceipt и активные PurchaseFile чеков закупки, вернуть (receipts, png_paths)."""
    receipts_q = await db.execute(
        select(PurchaseReceipt)
        .where(PurchaseReceipt.purchase_id == p.id)
        .order_by(PurchaseReceipt.id.asc())
    )
    receipts = list(receipts_q.scalars().all())

    files_q = await db.execute(
        select(PurchaseFile)
        .where(
            PurchaseFile.purchase_id == p.id,
            PurchaseFile.file_type.in_(RECEIPT_FILE_TYPES),
            or_(PurchaseFile.is_active.is_(True), PurchaseFile.is_active.is_(None)),
        )
        .order_by(PurchaseFile.id.asc())
    )
    receipt_files = list(files_q.scalars().all())

    png_paths = collect_receipt_png_paths_sync(p, receipts, receipt_files)
    return receipts, png_paths
