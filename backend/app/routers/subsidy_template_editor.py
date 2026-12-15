"""Визуальный конструктор шаблонов документов и живой предпросмотр (per-subsidy).

Вынесено в соседний роутер от app/routers/subsidy_templates.py для соблюдения
ПРАВИЛА №5 (< 500 строк на модуль). Регистрируется в app/routes.py рядом с
subsidy_templates.router на префиксе /api/subsidies.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from io import BytesIO
from typing import Optional
from urllib.parse import quote

from docxtpl import DocxTemplate
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.object_visibility import ensure_subsidy_visible
from app.auth.permissions import require_tab
from app.database import get_db
from app.routers.subsidy_templates import SUPPORTED_DOC_TYPES
from app.services.documents.blank_placeholders import render_docx
from app.services.documents.doc_types import DOC_TYPES, SUBSIDY_TEMPLATES_DIR
from app.services.documents.stages_finalize import DOCX_MEDIA_TYPE
from app.services.documents.template_html_docx import (
    docx_to_editor_html,
    editor_html_to_docx_bytes,
    sanitize_editor_html,
)
from app.services.documents.template_preview import (
    build_demo_context,
    list_visible_sample_purchases,
    render_template_preview,
    resolve_template_path_for_editor,
)

MAX_HTML_BYTES = 10 * 1024 * 1024  # 10 МБ с учётом base64-картинок

router = APIRouter(prefix="/api/subsidies", tags=["subsidies"])


class TemplatePreviewRequest(BaseModel):
    html: Optional[str] = Field(default=None, max_length=MAX_HTML_BYTES)
    purchase_id: Optional[int] = None


class TemplateSaveHtmlRequest(BaseModel):
    html: str = Field(..., max_length=MAX_HTML_BYTES)


def _validate_doc_type_and_size(doc_type: str, html: Optional[str] = None) -> None:
    if doc_type not in DOC_TYPES:
        raise HTTPException(400, f"Неизвестный тип документа: {doc_type}")
    if html is not None and len(html.encode("utf-8", errors="ignore")) > MAX_HTML_BYTES:
        raise HTTPException(413, "Размер HTML-шаблона превышает допустимый лимит 10 МБ")


def _safe_subsidy_template_dest(subsidy_id: int, doc_type: str) -> tuple[str, str]:
    base_dir = os.path.abspath(os.path.join(SUBSIDY_TEMPLATES_DIR, "subsidies", str(int(subsidy_id))))
    dest = os.path.abspath(os.path.join(base_dir, f"{doc_type}.docx"))
    if not dest.startswith(base_dir + os.sep):
        raise HTTPException(400, "Некорректный путь шаблона")
    return base_dir, dest


@router.get("/{subsidy_id}/templates/{doc_type}/editor")
async def get_template_editor_data(
    subsidy_id: int,
    doc_type: str,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_tab("subsidies")),
):
    """Загружает HTML текущего шаблона (кастомного или глобального) и список до 15 закупок."""
    _validate_doc_type_and_size(doc_type)
    await ensure_subsidy_visible(current_user, subsidy_id, db)

    tpl_path, _, _, is_custom = resolve_template_path_for_editor(doc_type, subsidy_id)
    if not os.path.exists(tpl_path):
        raise HTTPException(404, "Шаблон не найден")

    html = docx_to_editor_html(tpl_path)
    doc_label = SUPPORTED_DOC_TYPES.get(doc_type) or DOC_TYPES[doc_type][1].replace("_", " ")
    sample_purchases = await list_visible_sample_purchases(db, subsidy_id, current_user, limit=15)

    return {
        "doc_type": doc_type,
        "doc_label": doc_label,
        "is_custom": is_custom,
        "html": html,
        "sample_purchases": sample_purchases,
    }


@router.post("/{subsidy_id}/templates/{doc_type}/preview")
async def preview_template_html(
    subsidy_id: int,
    doc_type: str,
    body: TemplatePreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_tab("subsidies")),
):
    """Живой предпросмотр шаблона (на выбранной/последней закупке или демо-контексте)."""
    _validate_doc_type_and_size(doc_type, body.html)
    await ensure_subsidy_visible(current_user, subsidy_id, db)

    clean_html = sanitize_editor_html(body.html) if body.html is not None else None
    result = await render_template_preview(
        db=db,
        subsidy_id=subsidy_id,
        doc_type=doc_type,
        html=clean_html,
        purchase_id=body.purchase_id,
        current_user=current_user,
    )
    return {
        "ok": result["ok"],
        "preview_html": result.get("preview_html", ""),
        "source_mode": result.get("source_mode"),
        "purchase_id": result.get("purchase_id"),
        "purchase_label": result.get("purchase_label"),
        "error": result.get("error"),
        "warnings": result.get("warnings", []),
    }


@router.post("/{subsidy_id}/templates/{doc_type}/preview-docx")
async def preview_template_docx(
    subsidy_id: int,
    doc_type: str,
    body: TemplatePreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_tab("subsidies")),
):
    """Возвращает отрендеренный .docx предпросмотра для скачивания и проверки в Word."""
    _validate_doc_type_and_size(doc_type, body.html)
    await ensure_subsidy_visible(current_user, subsidy_id, db)

    clean_html = sanitize_editor_html(body.html) if body.html is not None else None
    result = await render_template_preview(
        db=db,
        subsidy_id=subsidy_id,
        doc_type=doc_type,
        html=clean_html,
        purchase_id=body.purchase_id,
        current_user=current_user,
    )
    if not result["ok"] or not result.get("docx_bytes"):
        raise HTTPException(422, detail=result.get("error") or "Не удалось отрендерить предпросмотр шаблона")

    filename = f"preview_{doc_type}_{subsidy_id}.docx"
    encoded_name = quote(filename, safe="-_.~")
    return Response(
        content=result["docx_bytes"],
        media_type=DOCX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{encoded_name}',
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@router.post("/{subsidy_id}/templates/{doc_type}/save-html")
async def save_template_from_html(
    subsidy_id: int,
    doc_type: str,
    body: TemplateSaveHtmlRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_tab("subsidies")),
):
    """Конвертирует HTML в .docx, проверяет Jinja-рендер и сохраняет как шаблон субсидии."""
    _validate_doc_type_and_size(doc_type, body.html)
    await ensure_subsidy_visible(current_user, subsidy_id, db)

    tpl_path, _, _, _ = resolve_template_path_for_editor(doc_type, subsidy_id)
    base_path = tpl_path if os.path.exists(tpl_path) else None
    clean_html = sanitize_editor_html(body.html)
    docx_bytes = editor_html_to_docx_bytes(clean_html, base_docx_path=base_path)

    try:
        tpl = DocxTemplate(BytesIO(docx_bytes))
        demo_ctx = build_demo_context(doc_type)
        render_docx(tpl, demo_ctx, apply_blanks=True, highlight_filled=False)
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Ошибка синтаксиса шаблона ({type(exc).__name__}): {str(exc)[:300]}",
        )

    subsidy_dir, dest = _safe_subsidy_template_dest(subsidy_id, doc_type)
    os.makedirs(subsidy_dir, exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".docx", dir=subsidy_dir)
    os.close(tmp_fd)
    try:
        with open(tmp_path, "wb") as f:
            f.write(docx_bytes)
        if os.path.exists(dest):
            shutil.copy2(dest, f"{dest}.bak")
        os.replace(tmp_path, dest)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    return {
        "ok": True,
        "doc_type": doc_type,
        "filename": f"{doc_type}.docx",
        "size": len(docx_bytes),
    }
