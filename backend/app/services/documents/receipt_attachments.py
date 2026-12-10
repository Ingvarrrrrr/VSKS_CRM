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


def _linked_receipt_file_ids(p: Purchase, rendered_receipt_ids: set[int]) -> set[int]:
    """Вернуть file_id записей acceptance_docs, связанных с уже отрендеренными чеками."""
    excluded: set[int] = set()
    docs = getattr(p, "acceptance_docs", None) or []
    if not isinstance(docs, list):
        return excluded
    for ad in docs:
        if not isinstance(ad, dict):
            continue
        rcpt_id = ad.get("receipt_id")
        file_id = ad.get("file_id")
        if rcpt_id in rendered_receipt_ids and file_id is not None:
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


def collect_receipt_png_paths_sync(
    p: Purchase,
    receipts: Iterable[PurchaseReceipt],
    receipt_files: Iterable[PurchaseFile],
) -> list[str]:
    """Синхронное ядро сбора PNG для чеков + прикреплённых файлов чеков (удобно для unit-тестов)."""
    png_paths: list[str] = []
    rendered_receipt_ids: set[int] = set()
    rendered_hashes: set[str] = set()

    for r in receipts:
        try:
            png_bytes = _render_receipt_png(r)
            png_paths.append(_write_png_bytes_to_temp(png_bytes))
            if getattr(r, "id", None) is not None:
                rendered_receipt_ids.add(int(r.id))
            rendered_hashes.add(hashlib.sha256(png_bytes).hexdigest())
        except Exception as exc:
            logger.warning("render receipt %s skipped: %s", getattr(r, "id", "?"), exc)

    excluded_file_ids = _linked_receipt_file_ids(p, rendered_receipt_ids)

    for pf in receipt_files:
        pf_id = getattr(pf, "id", None)
        if pf_id is not None and int(pf_id) in excluded_file_ids:
            continue
        content_hash = getattr(pf, "content_hash", None)
        if content_hash and content_hash in rendered_hashes:
            continue

        filepath = getattr(pf, "filepath", None) or ""
        if not filepath or not os.path.exists(filepath):
            logger.warning("receipt file %s missing on disk: %s", pf_id, filepath)
            continue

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
