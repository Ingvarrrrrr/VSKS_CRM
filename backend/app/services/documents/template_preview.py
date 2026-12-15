"""Живой предпросмотр шаблонов документов (на реальной закупке или демо-контексте).

ПРАВИЛО №6 (SSOT): для реальной закупки переиспользует существующие этапы
сборки контекста из generate.py / stages_* / contexts_* без дублирования формул.
"""
from __future__ import annotations

import logging
import os
import zipfile
from io import BytesIO
from typing import Any, Optional

from docxtpl import DocxTemplate
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.documents.blank_placeholders import (
    MISSING_CONTRACTOR_TEXT,
    MISSING_PURCHASE_TEXT,
    highlight_missing_placeholders_in_doc,
    render_docx,
)
from app.services.documents.case_forms import add_all_case_forms
from app.services.documents.contractor_override import load_contractor_override, merge_contractor_override
from app.services.documents.contexts_build import build_base_context_part1, build_base_context_part2
from app.services.documents.contexts_extra import (
    add_contractor_signatory_context,
    add_customer_context,
    add_day_words_context,
    add_fabrikant_context,
    add_genitive_forms,
    add_misc_purchase_context,
    add_phase28_context,
    add_prepayment_context,
)
from app.services.documents.contexts_org_people import add_chief_accountant_context
from app.services.documents.contexts_signatory_cases import enrich_document_signatories_and_orders
from app.services.documents.doc_types import DOC_TYPES, SUBSIDY_TEMPLATES_DIR
from app.services.documents.docx_normalization import _normalize_docx_bytes
from app.services.documents.docx_post import _strip_word_comments, strip_template_legend
from app.services.documents.org_name_case import org_name_exceptions
from app.services.documents.product_photos import make_photo_resolver
from app.services.documents.receipts_table import _insert_receipts_table_if_marker
from app.services.documents.stages_amounts import compute_amounts_and_vat, contract_date_parts
from app.services.documents.stages_approvers_list import (
    build_approvers_list,
    build_item_categories_str,
    load_approval_map,
)
from app.services.documents.stages_items import build_items_and_subject_kind
from app.services.documents.stages_load import load_purchase_and_relations
from app.services.documents.stages_postprocess import (
    _build_template_render_error,
    _rebuild_or_patch_approvers_table,
)
from app.services.documents.stages_receipts import build_contract_items_and_receipts_context
from app.services.documents.stages_relations import (
    build_feo_path,
    load_customer,
    load_event,
    load_subsidy,
    resolve_approvers,
    resolve_initiator,
    resolve_responsible_person,
)
from app.services.documents.stages_template_engine import make_base64_to_inline
from app.services.documents.template_html_docx import docx_to_editor_html, editor_html_to_docx_bytes
from app.services.documents.template_preview_demo import (  # noqa: F401
    attach_demo_receipt_png,
    build_demo_context,
)
from app.services.documents.templates import _resolve_doc_template_path

logger = logging.getLogger(__name__)

_LOCAL_TEMPLATES_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "templates")
)


def resolve_template_path_for_editor(doc_type: str, subsidy_id: Optional[int]) -> tuple[str, str, str, bool]:
    """Резолвит путь шаблона с учётом кастомной папки субсидии и dev-пути backend/templates."""
    template_path, template_file, filename_base = _resolve_doc_template_path(doc_type, subsidy_id)
    custom_exact = (
        os.path.join(SUBSIDY_TEMPLATES_DIR, "subsidies", str(subsidy_id), f"{doc_type}.docx")
        if subsidy_id
        else ""
    )
    is_custom = bool(custom_exact and os.path.exists(custom_exact))
    if not os.path.exists(template_path):
        local_cand = os.path.join(_LOCAL_TEMPLATES_DIR, template_file)
        if os.path.exists(local_cand):
            template_path = local_cand
    return template_path, template_file, filename_base, is_custom


def _load_docx_template_from_path(template_path: str) -> DocxTemplate:
    with open(template_path, "rb") as f:
        data = f.read()
    try:
        needs_norm = False
        with zipfile.ZipFile(BytesIO(data), "r") as zin:
            for name in zin.namelist():
                if name == "word/document.xml" or name.startswith(("word/header", "word/footer")):
                    chunk = zin.read(name)
                    if any(m in chunk for m in (b"<w:proofErr", b"<w:bookmark", b"<w:commentRange", b"<w:lastRenderedPageBreak")):
                        needs_norm = True
                        break
        if needs_norm:
            data, _ = _normalize_docx_bytes(data)
    except Exception:
        pass
    return DocxTemplate(BytesIO(data))


def format_purchase_label(p) -> str:
    num = getattr(p, "registry_number", None) or getattr(p, "purchase_number", None) or str(p.id)
    subj = (getattr(p, "subject", None) or "").strip()
    return f"№{num} — {subj[:60]}" if subj else f"№{num}"


async def list_visible_sample_purchases(
    db: AsyncSession,
    subsidy_id: int,
    current_user,
    limit: int = 15,
) -> list[dict[str, Any]]:
    """Возвращает до `limit` последних закупок субсидии, видимых пользователю."""
    from app.auth.object_visibility import ensure_purchase_visible
    from app.models.purchase import Purchase

    rows = (
        await db.execute(
            select(Purchase)
            .where(Purchase.subsidy_id == subsidy_id)
            .order_by(Purchase.id.desc())
            .limit(limit * 3)
        )
    ).scalars().all()

    out: list[dict[str, Any]] = []
    for p in rows:
        try:
            await ensure_purchase_visible(current_user, p.id, db)
        except HTTPException:
            continue
        out.append({
            "id": p.id,
            "label": format_purchase_label(p),
            "purchase_method": p.purchase_method,
            "status": p.status,
        })
        if len(out) >= limit:
            break
    return out


async def _find_latest_purchase(db: AsyncSession, subsidy_id: int, doc_type: str, current_user):
    from app.auth.object_visibility import ensure_purchase_visible
    from app.models.purchase import Purchase

    stmt = select(Purchase).where(Purchase.subsidy_id == subsidy_id)
    if doc_type == "service_note_advance":
        stmt = stmt.where(Purchase.purchase_method == "advance")
    stmt = stmt.order_by(Purchase.id.desc()).limit(10)

    for cand in (await db.execute(stmt)).scalars().all():
        try:
            await ensure_purchase_visible(current_user, cand.id, db)
            return cand
        except HTTPException:
            continue
    return None


async def _build_real_purchase_context(
    db: AsyncSession,
    pid: int,
    doc_type: str,
    tpl: DocxTemplate,
    current_user,
) -> tuple[dict, list[str], list[dict], Any]:
    """Собирает полный контекст закупки без записи в БД, переиспользуя generate.py pipeline."""
    from app.services.contractor_pii import user_can_view_contractor_pii
    from app.services.product_photo_store import load_photos_bulk
    from app.services.purchase_economy import purchase_economy_one

    p = await load_purchase_and_relations(db, pid)
    subsidy = await load_subsidy(db, p)
    customer_org, customer_ctr = await load_customer(db, subsidy)
    event = await load_event(db, p)
    selected_approvers, fh_pa_by_synth_id = await resolve_approvers(db, p, pid, doc_type, None)
    initiator = await resolve_initiator(db, current_user, None, subsidy, customer_org)
    feo_path, feo_level_1, feo_level_2, feo_level_3, item_feo_paths = await build_feo_path(db, p, doc_type)
    resolved_responsible, resolved_responsible_full = resolve_responsible_person(p, None)

    all_pids = [it.product_id for it in (p.items or [])] + [ci.product_id for ci in (p.contract_items or [])]
    photo_map = await load_photos_bulk(db, all_pids)
    resolve_photo = make_photo_resolver(tpl, photo_map=photo_map)

    items_list, subject_kind = build_items_and_subject_kind(p, doc_type, None, resolve_photo)
    approval_map = await load_approval_map(db, pid)
    base64_to_inline = make_base64_to_inline(tpl)
    item_categories_str = build_item_categories_str(p)
    approvers_list = build_approvers_list(
        selected_approvers, item_feo_paths, feo_path, p, resolved_responsible_full,
        approval_map, fh_pa_by_synth_id, tpl, base64_to_inline,
    )

    c = merge_contractor_override(p.contractor, await load_contractor_override(db, p.subsidy_id, p.contractor_id))
    cd_day, cd_month, cd_year = contract_date_parts(p)
    amounts = compute_amounts_and_vat(p, doc_type)
    amounts["economy_val"] = await purchase_economy_one(db, p.id)

    context = build_base_context_part1(
        p, subsidy, c, None, doc_type,
        feo_path, feo_level_1, feo_level_2, feo_level_3,
        resolved_responsible, resolved_responsible_full,
        items_list, item_categories_str, amounts,
    )
    await build_base_context_part2(
        context, p, subsidy, db, approvers_list, initiator, event,
        cd_day, cd_month, cd_year, c, subject_kind, amounts,
    )
    can_view_pii = await user_can_view_contractor_pii(current_user, db)
    add_phase28_context(context, subsidy, c, p, can_view_pii=can_view_pii)
    await add_genitive_forms(context, p, resolved_responsible_full, db, getattr(subsidy, "org_id", None), None)
    add_customer_context(context, customer_org, customer_ctr)
    await add_chief_accountant_context(context, db, customer_org)
    await add_fabrikant_context(context, db, p)
    add_misc_purchase_context(context, p, subsidy)
    add_contractor_signatory_context(context, c, customer_org=customer_org)
    add_prepayment_context(context, p)
    add_day_words_context(context, p)
    enrich_document_signatories_and_orders(context, p, subsidy)
    add_all_case_forms(context, org_name_exceptions(customer_org))

    receipt_png_paths = await build_contract_items_and_receipts_context(context, p, db, tpl, pid, doc_type)
    return context, receipt_png_paths, approvers_list, p


def _format_preview_error(exc: Exception, doc_type: str) -> str:
    http_exc = _build_template_render_error(exc, 0, doc_type, f"{doc_type}.docx")
    detail = http_exc.detail
    if isinstance(detail, dict):
        msg = detail.get("message") or str(exc)
        hint = detail.get("hint")
        return f"{msg}. {hint}" if hint else msg
    return str(exc)


async def render_template_preview(
    db: Optional[AsyncSession],
    subsidy_id: int,
    doc_type: str,
    html: Optional[str],
    purchase_id: Optional[int],
    current_user,
) -> dict[str, Any]:
    """Рендерит шаблон (из HTML или файла на диске) на реальной закупке или демо-контексте."""
    if doc_type not in DOC_TYPES:
        return {
            "ok": False, "preview_html": "", "docx_bytes": None, "source_mode": "demo",
            "purchase_id": None, "purchase_label": None,
            "error": f"Неизвестный тип документа: {doc_type}", "warnings": [],
        }

    warnings: list[str] = []
    temp_files: list[str] = []
    source_mode, used_pid, used_label = "demo", None, None

    try:
        tpl_path, _, _, _ = resolve_template_path_for_editor(doc_type, subsidy_id)
        if html is not None:
            base_path = tpl_path if os.path.exists(tpl_path) else None
            tpl = DocxTemplate(BytesIO(editor_html_to_docx_bytes(html, base_docx_path=base_path)))
        else:
            if not os.path.exists(tpl_path):
                return {
                    "ok": False, "preview_html": "", "docx_bytes": None, "source_mode": "demo",
                    "purchase_id": None, "purchase_label": None,
                    "error": f"Файл шаблона для «{doc_type}» не найден", "warnings": [],
                }
            tpl = _load_docx_template_from_path(tpl_path)

        target_purchase = None
        if db is not None:
            if purchase_id is not None:
                from app.auth.object_visibility import ensure_purchase_visible
                target_purchase = await ensure_purchase_visible(current_user, purchase_id, db)
                if target_purchase.subsidy_id != subsidy_id:
                    raise HTTPException(404, "Закупка не найдена")
            else:
                target_purchase = await _find_latest_purchase(db, subsidy_id, doc_type, current_user)

        approvers_list: list[dict] = []
        receipt_png_paths: list[str] = []
        if target_purchase is not None and db is not None:
            source_mode, used_pid = "purchase", target_purchase.id
            context, receipt_png_paths, approvers_list, loaded_p = await _build_real_purchase_context(
                db, target_purchase.id, doc_type, tpl, current_user
            )
            used_label = format_purchase_label(loaded_p)
            temp_files.extend(receipt_png_paths)
            if doc_type == "service_note_advance" and not receipt_png_paths:
                warnings.append("У выбранной закупки нет прикреплённых или распознанных чеков")
        else:
            source_mode = "demo"
            context = build_demo_context(doc_type)
            approvers_list = context.get("approvers", [])
            if doc_type == "service_note_advance":
                demo_pngs = attach_demo_receipt_png(context, tpl)
                receipt_png_paths.extend(demo_pngs)
                temp_files.extend(demo_pngs)

        render_docx(tpl, context, apply_blanks=True, highlight_filled=True)
        highlight_missing_placeholders_in_doc(getattr(tpl, "docx", None))

        if doc_type == "approval_sheet" and approvers_list:
            rendered_bytes = _rebuild_or_patch_approvers_table(tpl, approvers_list, receipt_png_paths).getvalue()
        else:
            _insert_receipts_table_if_marker(tpl.docx, receipt_png_paths)
            out_buf = BytesIO()
            tpl.save(out_buf)
            rendered_bytes = out_buf.getvalue()

        rendered_bytes = strip_template_legend(_strip_word_comments(rendered_bytes))
        preview_html = docx_to_editor_html(rendered_bytes)

        if MISSING_CONTRACTOR_TEXT in preview_html or MISSING_PURCHASE_TEXT in preview_html:
            warnings.append("Часть полей не заполнена в данных (выделена розовым)")

        return {
            "ok": True,
            "preview_html": preview_html,
            "docx_bytes": rendered_bytes,
            "source_mode": source_mode,
            "purchase_id": used_pid,
            "purchase_label": used_label,
            "error": None,
            "warnings": warnings,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Template preview render failed (%s): %s", doc_type, exc)
        return {
            "ok": False, "preview_html": "", "docx_bytes": None,
            "source_mode": source_mode, "purchase_id": used_pid, "purchase_label": used_label,
            "error": _format_preview_error(exc, doc_type), "warnings": warnings,
        }
    finally:
        for path in temp_files:
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
