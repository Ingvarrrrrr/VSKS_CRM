"""Purchase-receipts import endpoints: FNS JSON export, QR scan, QR fetch.

Split out of app/routers/purchase_receipts.py (Правило №5, сессия 2026-09-08).
"""
import json
import logging
import os
from typing import List

import anyio
import httpx
from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_receipt import PurchaseReceipt
from app.models.user import User
from app.schemas.schemas import ReceiptOut
from app.services.receipt_identity import (
    active_purchase_duplicate_filter,
    find_duplicate_receipt,
    find_soft_duplicate_receipt,
)
from app.services.receipts_creation import _create_receipt_with_items, _raise_receipt_duplicate_detail
from app.services.receipts_parsing import (
    _parse_fns_json_receipt,
    _parse_proverkacheka_html_receipt,
    _parse_qr_string,
    classify_proverkacheka_error,
)

router = APIRouter(prefix="/api/purchases", tags=["receipts"])
logger = logging.getLogger(__name__)


@router.post("/{purchase_id}/receipts/import-json", response_model=List[ReceiptOut])
async def import_receipt_json(
    purchase_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Import one or more receipts from FNS mobile-app JSON export."""
    if not (file.filename or "").lower().endswith('.json'):
        raise HTTPException(400, "Поддерживается только .json")

    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    content = await file.read()
    try:
        raw_text = content.decode("utf-8-sig") if isinstance(content, (bytes, bytearray)) else str(content).lstrip("\ufeff")
        payload = json.loads(raw_text)
    except Exception:
        raise HTTPException(400, "Не удалось распарсить JSON")

    if isinstance(payload, dict):
        if isinstance(payload.get("receipts"), list):
            payload = payload["receipts"]
        elif isinstance(payload.get("tickets"), list):
            payload = payload["tickets"]
        elif isinstance(payload.get("documents"), list):
            payload = payload["documents"]
        elif isinstance(payload.get("checks"), list):
            payload = payload["checks"]
        elif isinstance(payload.get("data"), list):
            payload = payload["data"]
        else:
            payload = [payload]
    elif not isinstance(payload, list):
        payload = [payload]

    results: List[ReceiptOut] = []
    conflicts: List = []
    for idx, entry in enumerate(payload):
        if not isinstance(entry, dict):
            logger.warning(
                "import_receipt_json: пропуск записи #%s (purchase_id=%s): ожидался dict, получено %s",
                idx, purchase_id, type(entry).__name__,
            )
            continue
        try:
            data = _parse_fns_json_receipt(entry)
            r = await _create_receipt_with_items(
                purchase_id, data, 'json_import', entry, db
            )
            # Сериализуем сразу в ReceiptOut, чтобы последующий rollback() при сбое
            # другого чека не протушил ORM-объекты уже сохранённых чеков.
            results.append(ReceiptOut.model_validate(r))
        except HTTPException as he:
            if hasattr(db, "rollback"):
                await db.rollback()
            # Conflict (409) = receipt linked to another purchase — surface to user.
            if he.status_code == 409:
                conflicts.append(he.detail)
            logger.warning(
                "import_receipt_json: пропуск записи #%s (purchase_id=%s, HTTP %s): %s",
                idx, purchase_id, he.status_code, he.detail,
            )
            continue
        except Exception as exc:
            if hasattr(db, "rollback"):
                await db.rollback()
            logger.warning(
                "import_receipt_json: пропуск записи #%s (purchase_id=%s): %s: %s",
                idx, purchase_id, type(exc).__name__, exc,
            )
            continue
    if not results and conflicts:
        # All entries conflicted — bubble first message up so the user sees it.
        raise HTTPException(409, detail=conflicts[0])
    return results


@router.post("/{purchase_id}/receipts/import-html", response_model=List[ReceiptOut])
async def import_receipt_html(
    purchase_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Import one receipt from a saved proverkacheka.com check HTML page.

    Владелец: «нельзя перетащить PDF/HTML, только TIF» — жалоба 2026-09-15.
    HTML-экспорт от proverkacheka.com не несёт JSON, но его таблица позиций
    машиночитаема тем же парсером, что уже используется как fallback-путь
    для /from-qr-fetch (services/receipts_parsing.py::
    _extract_items_from_proverkacheka_html) — переиспользуется здесь, а не
    дублируется (ПРАВИЛО №6). Тот же ответ (List[ReceiptOut]) и тот же путь
    дедупликации (_create_receipt_with_items), что у import-json.
    """
    name_lower = (file.filename or "").lower()
    if not (name_lower.endswith('.html') or name_lower.endswith('.htm')):
        raise HTTPException(400, "Поддерживается только .html/.htm")

    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    content = await file.read()
    try:
        html_text = content.decode('utf-8')
    except UnicodeDecodeError:
        try:
            html_text = content.decode('cp1251')
        except UnicodeDecodeError:
            html_text = content.decode('utf-8', errors='replace')

    data = _parse_proverkacheka_html_receipt(html_text)
    if not data.get('items'):
        raise HTTPException(
            400,
            "Не удалось распознать чек в HTML-файле (ожидается страница "
            "proverkacheka.com с таблицей позиций). Файл можно прикрепить "
            "как обычный документ.",
        )

    receipt = await _create_receipt_with_items(
        purchase_id, data, 'html_import',
        {"proverkacheka": {"data": {"html": html_text}}}, db,
    )
    return [receipt]


@router.post("/{purchase_id}/receipts/from-qr", response_model=ReceiptOut)
async def import_receipt_qr(
    purchase_id: int,
    qr: str = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Create a receipt from a QR-string. No items (admin adds them later)."""
    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    data = _parse_qr_string(qr)
    if not data.get('fiscal_drive_number'):
        raise HTTPException(400, "QR не содержит фискальных данных")

    return await _create_receipt_with_items(
        purchase_id, data, 'qr_scan', {'qr': qr}, db,
    )


async def _fetch_and_create_receipt_from_qr(
    purchase_id: int,
    qr: str,
    db: AsyncSession,
) -> PurchaseReceipt:
    """Общее тело for from-qr-fetch (сессия 2026-09-08) — вынесено в отдельную
    функцию 2026-09-29, чтобы новый /receipts/from-file-qr (PDF/TIFF/HEIC —
    QR найден при рендере/декодировании файла на бэкенде) звал РОВНО ТОТ ЖЕ
    путь дедупликации + запроса в proverkacheka.com + создания чека, а не
    копию тела эндпоинта (ПРАВИЛО №6). Поднимает HTTPException как раньше —
    вызывающие эндпоинты её не перехватывают, отдают как есть."""
    qr = (qr or '').strip()
    if not qr:
        raise HTTPException(400, "Пустая QR-строка")

    # Phase 24: pre-check duplicate by fiscal triple BEFORE hitting FNS API.
    # ФНС режет повторные обращения по тому же чеку → лучше отдать осмысленную
    # ошибку «уже заведён» чем «Превышено количество обращений».
    qr_data = _parse_qr_string(qr)
    fn = qr_data.get('fiscal_drive_number')
    fd = qr_data.get('fiscal_document_number')
    fp = qr_data.get('fiscal_sign')

    async def _find_existing_by_qr():
        """Найти существующий чек по любым доступным полям из QR.
        Чем больше совпало — тем выше уверенность."""
        dup_filter = active_purchase_duplicate_filter(current_purchase_id=purchase_id)
        # 1) Точная фискальная тройка — receipt_identity.find_duplicate_receipt,
        # единственный поиск дублей (ПРАВИЛО №6): ищет и по колонкам, и по
        # raw_json['qr'] у копий субсидии, где колонки обнулены (см. docstring
        # app/services/receipt_identity.py).
        if fn and fd and fp:
            row = await find_duplicate_receipt(db, fn, fd, fp, current_purchase_id=purchase_id)
            if row:
                return row
        # 2) Пара fn+fd (старые записи могли сохраниться без fp)
        if fn and fd:
            row = (await db.execute(
                select(PurchaseReceipt)
                .join(Purchase, Purchase.id == PurchaseReceipt.purchase_id)
                .where(
                    PurchaseReceipt.fiscal_drive_number == fn,
                    PurchaseReceipt.fiscal_document_number == fd,
                    dup_filter,
                )
                .limit(1)
            )).scalar_one_or_none()
            if row:
                return row
        # 3) fn + дата + сумма из QR (для очень старых записей без fd/fp)
        dt = qr_data.get('receipt_datetime')
        total = qr_data.get('total_sum')
        if fn and dt and total is not None:
            row = (await db.execute(
                select(PurchaseReceipt)
                .join(Purchase, Purchase.id == PurchaseReceipt.purchase_id)
                .where(
                    PurchaseReceipt.fiscal_drive_number == fn,
                    PurchaseReceipt.receipt_datetime == dt,
                    PurchaseReceipt.total_sum == total,
                    dup_filter,
                )
                .limit(1)
            )).scalar_one_or_none()
            if row:
                return row
        return None

    async def _find_existing_loose():
        """Loose поиск: только fn+fd (без fp), затем dt+inn+sum."""
        dup_filter = active_purchase_duplicate_filter(current_purchase_id=purchase_id)
        parsed = _parse_qr_string(qr) or {}
        fn2 = parsed.get('fiscal_drive_number')
        fd2 = parsed.get('fiscal_document_number')
        if fn2 and fd2:
            row = (await db.execute(
                select(PurchaseReceipt)
                .join(Purchase, Purchase.id == PurchaseReceipt.purchase_id)
                .where(
                    PurchaseReceipt.fiscal_drive_number == fn2,
                    PurchaseReceipt.fiscal_document_number == fd2,
                    dup_filter,
                )
                .limit(1)
            )).scalar_one_or_none()
            if row:
                return row
        # Fallback: dt+inn+sum
        row = await find_soft_duplicate_receipt(
            db, parsed.get('seller_inn'), parsed.get('receipt_datetime'), parsed.get('total_sum'),
            current_purchase_id=purchase_id,
        )
        if row:
            return row
        return None

    async def _raise_receipt_duplicate(existing_row):
        """Поднять structured 409 со ссылкой на документ (закупку/авансовый отчёт),
        где этот чек уже есть. Формулировка — в общем хелпере
        _raise_receipt_duplicate_detail, чтобы все точки входа (QR, JSON-импорт,
        ручной ввод) говорили одно и то же."""
        await _raise_receipt_duplicate_detail(existing_row.purchase_id, purchase_id, existing_row.id, db)

    pre_existing = await _find_existing_by_qr() or await _find_existing_loose()
    if pre_existing:
        await _raise_receipt_duplicate(pre_existing)

    from app.services.proverkacheka_client import fetch_proverkacheka_check
    try:
        payload = await fetch_proverkacheka_check(qr)
    except HTTPException as exc:
        if isinstance(exc.detail, dict) and exc.detail.get("code") in ("FNS_RATE_LIMIT", "RECEIPT_PENDING"):
            again = await _find_existing_by_qr() or await _find_existing_loose()
            if again:
                await _raise_receipt_duplicate(again)
        raise exc

    # RATE_LIMIT/PENDING check for duplicate fallback
    body = payload.get("data") or {}
    receipt_obj = body.get("json") if isinstance(body, dict) else None
    if not isinstance(receipt_obj, dict):
        raise HTTPException(502, "Ответ proverkacheka.com без данных чека")

    data = _parse_fns_json_receipt(receipt_obj)
    if not data.get("fiscal_drive_number"):
        # fall back to QR fields if proverkacheka returned partial data
        qr_data = _parse_qr_string(qr)
        for k, v in qr_data.items():
            if v and not data.get(k):
                data[k] = v

    return await _create_receipt_with_items(
        purchase_id, data, 'qr_scan', {"qr": qr, "proverkacheka": payload}, db,
    )


@router.post("/{purchase_id}/receipts/from-qr-fetch", response_model=ReceiptOut)
async def import_receipt_qr_fetch(
    purchase_id: int,
    qr: str = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Fetch full receipt (with items) from proverkacheka.com API by QR string.

    Requires PROVERKACHEKA_TOKEN in env. Returns the same shape as JSON-import:
    fiscal data + items auto-matched against the catalog (match_confirmed=False).
    """
    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")
    return await _fetch_and_create_receipt_from_qr(purchase_id, qr, db)


@router.post("/{purchase_id}/receipts/from-file-qr", response_model=ReceiptOut)
async def import_receipt_from_file_qr(
    purchase_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Найти QR фискального чека в файле, который браузер не может прочитать
    сам (canvas/createImageBitmap не открывают PDF/TIFF/HEIC — см.
    utils/qrDecode.ts на фронте) — PDF, HEIC/HEIF, TIFF.

    Баг 2026-09-29 (авансовый отчёт РЕЕ-2026-00960): PDF-чек (распечатка
    письма с QR внутри) раньше сразу уходил в обычное прикрепление файла —
    ни один код-путь даже не пытался найти в нём QR (владелец: «чек был с
    QR-кодом, но позиции не загрузились»). PDF рендерится постранично
    (app/services/receipt_pdf_qr.py::extract_qr_from_pdf_bytes, до 20 страниц,
    poppler-utils уже в образе — новых системных зависимостей нет); TIFF/HEIC
    декодируются напрямую тем же _try_decode_qr, что и обычные фото
    (ПРАВИЛО №6 — один декодер на все форматы, не второй).

    QR не найден → 422 FILE_QR_NOT_FOUND с понятным текстом — фронт
    (usePurchaseReceipts.ts) в этом случае откатывается на attachReceiptFile,
    как и раньше для нераспознанных чеков."""
    purchase = await db.get(Purchase, purchase_id)
    if not purchase:
        raise HTTPException(404, "Закупка не найдена")

    filename = file.filename or ""
    content = await file.read()
    if not content:
        raise HTTPException(400, "Пустой файл")

    from app.services.receipt_pdf_qr import extract_qr_from_receipt_upload
    qr = await anyio.to_thread.run_sync(extract_qr_from_receipt_upload, filename, content)
    if not qr:
        is_pdf = filename.lower().endswith(".pdf")
        raise HTTPException(422, detail={
            "code": "FILE_QR_NOT_FOUND",
            "message": (
                "QR-код в PDF не найден — позиции введите вручную или загрузите фото чека."
                if is_pdf else
                "QR-код в файле не найден — позиции введите вручную или загрузите фото чека."
            ),
        })

    return await _fetch_and_create_receipt_from_qr(purchase_id, qr, db)
