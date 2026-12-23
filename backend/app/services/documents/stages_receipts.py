"""generate_document: contract_items context + advance-report receipts images.

Split out of app/routers/documents.py::generate_document (wave 3f refactor).
Wraps the whole block in the same try/except → structured
DOCUMENT_GENERATION_FAILED 500 as the original "Phase 26-U" comment describes.
"""
import logging
import re
import zipfile

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from docxtpl import DocxTemplate, InlineImage
from docx.shared import Cm as _Cm

from app.models.purchase import Purchase
from app.services.documents.advance_amount import resolve_advance_items_total
from app.services.documents.advance_events_context import apply_advance_events_context
from app.services.documents.doc_types import RECEIPTS_LIST_MARKER, RECEIPTS_TABLE_MARKER
from app.services.documents.contexts import _build_contract_items_context
from app.services.documents.contexts_contractors import apply_advance_contractors_context
from app.services.documents.formatting import _fmt_money, _rubles_to_words
from app.services.documents.receipt_attachments import collect_purchase_receipts_and_pngs

logger = logging.getLogger(__name__)


def _extract_template_xml(tpl: DocxTemplate) -> str:
    """Аккуратно читает XML тела шаблона до рендеринга, не ломая `tpl.init_docx()`."""
    try:
        if hasattr(tpl, "init_docx"):
            tpl.init_docx(reload=False)
        if hasattr(tpl, "get_xml"):
            xml = tpl.get_xml() or ""
            if hasattr(tpl, "patch_xml"):
                xml = tpl.patch_xml(xml)
            return xml
    except Exception:
        logger.debug("Failed to read template xml via tpl.get_xml()", exc_info=True)

    tpl_file = getattr(tpl, "template_file", None)
    if tpl_file is None:
        return ""
    saved_pos = None
    try:
        if hasattr(tpl_file, "tell") and hasattr(tpl_file, "seek"):
            saved_pos = tpl_file.tell()
            tpl_file.seek(0)
        with zipfile.ZipFile(tpl_file, "r") as zf:
            if "word/document.xml" in zf.namelist():
                return zf.read("word/document.xml").decode("utf-8", errors="ignore")
    except Exception:
        logger.debug("Failed to read template xml from template_file", exc_info=True)
    finally:
        if saved_pos is not None:
            try:
                tpl_file.seek(saved_pos)
            except Exception:
                pass
    return ""


def _inspect_template_receipt_columns(tpl: DocxTemplate) -> tuple[bool, bool]:
    """Определяет, какие из legacy-потоков left_receipts/right_receipts есть в шаблоне."""
    xml = _extract_template_xml(tpl)
    if not xml:
        return False, False
    has_left = bool(re.search(r"\bleft_receipts\b", xml))
    has_right = bool(re.search(r"\bright_receipts\b", xml))
    return has_left, has_right


async def build_contract_items_and_receipts_context(
    context: dict, p: Purchase, db: AsyncSession, tpl: DocxTemplate, pid: int, doc_type: str,
) -> list:
    """Mutates `context` in place; returns receipt_png_paths (Phase 26-ggg:
    scoped outside the try in the original so the post-render receipts-table
    insert can see it even if nothing was appended here)."""
    receipt_png_paths: list = []
    try:
        ci_ctx = await _build_contract_items_context(p, db)
        context.update(ci_ctx)

        # Phase 26-R: receipts images for advance reports' service note
        if p.purchase_method == "advance":
            _receipts, receipt_png_paths = await collect_purchase_receipts_and_pngs(p, db)
            apply_advance_contractors_context(context, p, receipts=_receipts)
            await apply_advance_events_context(context, p, db)

            adv_items_total = resolve_advance_items_total(p)
            if adv_items_total is not None:
                receipts_total_val = adv_items_total
                if doc_type == "service_note_advance":
                    context["contract_items_total"] = _fmt_money(adv_items_total)
                    context["contract_items_total_numeric"] = adv_items_total
            else:
                receipts_total_val = sum(float(getattr(r, "total_sum", 0) or 0) for r in _receipts)
            context["receipts_total"] = _fmt_money(receipts_total_val)
            context["receipts_total_words"] = _rubles_to_words(receipts_total_val)
            context["total_sum"] = _fmt_money(receipts_total_val)

            # Phase 26-fff: одно превью PNG используется для нескольких InlineImage
            # с разной шириной — для разных layouts в шаблоне.
            #   default (6.5cm) → одиночная колонка/полный текст СЗ
            #   small (4.5cm)   → 2-колоночная таблица с узкими ячейками
            #   full  (14cm)    → отдельная страница на чек
            receipt_images = []        # default 6.5 cm — backward compat
            receipt_images_small = []  # 4.5 cm — для 2-col layouts
            receipt_images_full = []   # 14 cm — для full-width layouts
            for _png_path in receipt_png_paths:
                try:
                    receipt_images.append(InlineImage(tpl, _png_path, width=_Cm(6.5)))
                    receipt_images_small.append(InlineImage(tpl, _png_path, width=_Cm(4.5)))
                    receipt_images_full.append(InlineImage(tpl, _png_path, width=_Cm(14)))
                except Exception as _re:
                    logger.warning("attach receipt png %s skipped: %s", _png_path, _re)
            context["receipts"] = receipt_images
            context["receipt_images"] = receipt_images  # alias
            context["receipts_small"] = receipt_images_small
            context["receipts_full"] = receipt_images_full
            # Phase 26-ggg: sentinel-маркеры. Пользователь ставит {{ receipts_table }}
            # (2 колонки) или {{ receipts_list }} (1 колонка подряд) одним параграфом —
            # после render текст становится маркером, post-process заменяет на
            # настоящую docx-таблицу с PNG чеков в каждой ячейке.
            context["receipts_table"] = RECEIPTS_TABLE_MARKER
            context["receipts_list"] = RECEIPTS_LIST_MARKER
            # Phase 26-LL: chunked в пары для таблицы 2 колонки в шаблоне СЗ
            receipt_pairs = []
            for _i in range(0, len(receipt_images_small), 2):
                _left = receipt_images_small[_i]
                _right = receipt_images_small[_i + 1] if _i + 1 < len(receipt_images_small) else None
                receipt_pairs.append({'left': _left, 'right': _right})
            context["receipt_pairs"] = receipt_pairs
            # Phase 26-RR: split на 2 потока для статичной таблицы 1×2 в шаблоне.
            # Защита от одноколоночного кастомного шаблона (например ФАДМ_2026):
            # если в шаблоне упомянут только один из потоков (только right_receipts
            # или только left_receipts), отдаём ему ВСЕ чеки, а не половину.
            has_left, has_right = _inspect_template_receipt_columns(tpl)
            if has_right and not has_left:
                context["left_receipts"] = receipt_images_small[::2]
                context["right_receipts"] = list(receipt_images_small)
            elif has_left and not has_right:
                context["left_receipts"] = list(receipt_images_small)
                context["right_receipts"] = receipt_images_small[1::2]
            else:
                context["left_receipts"] = receipt_images_small[::2]
                context["right_receipts"] = receipt_images_small[1::2]
        else:
            apply_advance_contractors_context(context, p, receipts=None)
            await apply_advance_events_context(context, p, db)
            context["receipts"] = []
            context["receipt_images"] = []
            context["receipts_small"] = []
            context["receipts_full"] = []
            context["receipt_pairs"] = []
            context["left_receipts"] = []
            context["right_receipts"] = []
            context["receipts_table"] = ""  # marker отсутствует — paragraph будет пустой
            context["receipts_list"] = ""
            receipt_png_paths = []
    except HTTPException:
        raise
    except Exception as _ctx_exc:
        import traceback as _tb
        logger.exception("Document context build failed (pre-render) for purchase %s, doc_type=%s", pid, doc_type)
        _err_class = type(_ctx_exc).__name__
        _err_msg = str(_ctx_exc)
        _err_tb = "".join(_tb.format_exception(type(_ctx_exc), _ctx_exc, _ctx_exc.__traceback__))[:4000]
        raise HTTPException(500, detail={
            "code": "DOCUMENT_GENERATION_FAILED",
            "message": f"Не удалось сформировать данные для «{doc_type}»: {_err_class}",
            "doc_type": doc_type,
            "purchase_id": pid,
            "error_class": _err_class,
            "error_raw": _err_msg,
            "traceback": _err_tb,
            "hint": (
                "Ошибка при сборке контекста шаблона (до рендеринга). "
                "Возможные причины: ошибка загрузки чеков/изображений, "
                "проблема с данными закупки (FK, пустые обязательные поля), "
                "отсутствующая зависимость (PIL, qrcode). "
                "Передайте администратору error_class + traceback."
            ),
        })

    return receipt_png_paths
