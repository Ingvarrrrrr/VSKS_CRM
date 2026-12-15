"""Поиск и автосоздание контрагента по ИНН продавца из чека.

Вынесено из app/services/receipts_creation.py для соблюдения ПРАВИЛА №5 (< 500 строк);
_create_or_enrich_contractor_from_receipt реэкспортируется из receipts_creation.py.
"""
from __future__ import annotations

import asyncio as _asyncio_egrul
import logging as _lg_egrul
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


async def _create_or_enrich_contractor_from_receipt(seller_inn: str, seller_name: str, db: AsyncSession):
    """Phase 26-CCC: создаёт новый Contractor из данных чека.

    Сначала пытается обогатить через ЕГРЮЛ/ЕГРИП — наименование, КПП, ОГРН,
    адрес, руководитель. При ошибке/таймауте либо если записи нет — fallback
    на имя продавца из чека, загрузка чека не блокируется и не падает.
    """
    from app.models.contractor import Contractor as _Ctr
    from app.services.contractor_lookup import fetch_egrul_row, _split_signatory

    _log = _lg_egrul.getLogger(__name__)
    clean_inn = str(seller_inn or "").strip()[:12]

    row = None
    try:
        row = await _asyncio_egrul.wait_for(
            fetch_egrul_row(clean_inn, timeout=3, max_attempts=3, poll_delay=0.8),
            timeout=5,
        )
    except Exception as e:
        _log.warning(
            f"ЕГРЮЛ lookup для ИНН {clean_inn} не удался ({e}); "
            f"fallback на seller_name из чека"
        )

    if row:
        _signatory, _signatory_position = _split_signatory(row.get("g"))
        return _Ctr(
            inn=clean_inn,
            name=(row.get("c") or row.get("n") or seller_name or f"ИНН {clean_inn}")[:500],
            full_name=(row.get("n")[:1000] if row.get("n") else None),
            ogrn=(row.get("o")[:20] if row.get("o") else None),
            kpp=(row.get("p")[:9] if row.get("p") else None),
            address=row.get("a"),
            org_type=(
                "ИП" if len(clean_inn) == 12
                else ("Юр.лицо" if row.get("o") else None)
            ),
            signatory=(_signatory[:255] if _signatory else None),
            signatory_position=(_signatory_position[:255] if _signatory_position else None),
        )
    return _Ctr(inn=clean_inn, name=(seller_name or f"ИНН {clean_inn}")[:500])


async def resolve_or_create_receipt_contractor(
    seller_inn: Optional[str],
    seller_name: Optional[str],
    db: AsyncSession,
) -> Optional[int]:
    """Глобально ищет контрагента по TRIM(inn); при отсутствии создаёт в savepoint."""
    clean_inn = str(seller_inn or "").strip()
    if not clean_inn or len(clean_inn) > 12:
        return None

    from app.models.contractor import Contractor as _Contractor

    async def _find_global() -> Optional[_Contractor]:
        return (await db.execute(
            select(_Contractor)
            .where(func.trim(_Contractor.inn) == clean_inn)
            .order_by(_Contractor.id.asc())
            .limit(1)
        )).scalar_one_or_none()

    existing_c = await _find_global()
    if existing_c:
        return existing_c.id

    new_c = await _create_or_enrich_contractor_from_receipt(clean_inn, seller_name, db)
    try:
        async with db.begin_nested():
            db.add(new_c)
            await db.flush()
        return new_c.id
    except IntegrityError:
        existing_c = await _find_global()
        if existing_c:
            return existing_c.id
        raise
