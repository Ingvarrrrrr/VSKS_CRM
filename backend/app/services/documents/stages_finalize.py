"""generate_document: strip Word review comments from the final bytes, build
the download filename and response headers.

Split out of app/routers/documents.py::generate_document (wave 3f refactor).
"""
from io import BytesIO
from urllib.parse import quote

from app.services.documents.templates import build_safe_docx_filename
from app.services.documents.docx_post import _strip_word_comments, strip_template_legend

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def finalize_response(
    buf: BytesIO,
    p,
    pid: int,
    filename_base: str,
    fallback_info: dict | None,
    *,
    subsidy=None,
):
    """Returns (buf, media_type, headers) ready for StreamingResponse."""
    # ── Strip Word review comments (template-author hints) from the final file ──
    # Templates carry Word comments explaining {{tags}} to whoever edits the
    # .docx TEMPLATE; docxtpl's render leaves them in place, so they must be
    # cut here before the file reaches the counterparty. Runs after render,
    # ТЗ append, methodology attach and merge, so it always sees the final bytes.
    buf.seek(0)
    buf = BytesIO(_strip_word_comments(buf.read()))
    # ── Strip the «ЛЕГЕНДА» template-authoring block (ПРАВИЛО №6: единственное
    # место удаления — strip_template_legend, docx_post.py) — готовый документ
    # закупки её не содержит, сам шаблон (скачивание) не трогаем.
    buf.seek(0)
    buf = BytesIO(strip_template_legend(buf.read()))

    adv_part = ""
    adv_budget = 100
    if getattr(p, "purchase_method", None) == "advance":
        from app.services.advance_title import (
            _sanitize_filename_segment,
            format_advance_filename_part,
            resolve_purchase_advance_amount,
        )
        sub_name = (
            getattr(subsidy, "name", None)
            or getattr(getattr(p, "subsidy", None), "name", None)
            or getattr(p, "subsidy_name", None)
        )
        ru = getattr(p, "reimbursement_user", None)
        rec_name = (
            (getattr(ru, "full_name", None) or getattr(ru, "username", None))
            if ru is not None
            else getattr(p, "reimbursement_user_name", None)
        )
        base_clean = _sanitize_filename_segment(filename_base) or "Документ"
        adv_budget = max(30, 145 - len(base_clean) - 1)
        num_val = getattr(p, "registry_number", None) or getattr(p, "purchase_number", None) or pid
        adv_part = format_advance_filename_part(
            sub_name,
            rec_name,
            resolve_purchase_advance_amount(p),
            getattr(p, "subject", None),
            number=num_val,
            max_len=adv_budget,
        )

    if adv_part:
        safe_name = build_safe_docx_filename(
            filename_base,
            adv_part,
            "",
            max_len=150,
            subject_max_len=adv_budget,
        )
    else:
        safe_name = build_safe_docx_filename(
            filename_base,
            getattr(p, "subject", "") or "",
            str(p.registry_number or pid),
        )
    encoded_name = quote(safe_name, safe="-_.~")
    ascii_stem = safe_name[:-5].encode("ascii", "ignore").decode("ascii").strip("._- ")
    ascii_fallback = f"{ascii_stem}.docx" if any(ch.isalnum() for ch in ascii_stem) else "document.docx"
    resp_headers: dict = {
        "Content-Disposition": f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}'
    }
    # phase31-02: surface non-silent fallback via response headers
    if fallback_info:
        resp_headers["X-Template-Fallback"] = "1"
        resp_headers["X-Template-Fallback-Reason"] = quote(fallback_info["reason"][:200], safe="")
        resp_headers["X-Template-Fallback-Original"] = quote(fallback_info["original"], safe="")

    return buf, DOCX_MEDIA_TYPE, resp_headers
