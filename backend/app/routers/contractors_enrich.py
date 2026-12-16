"""Массовое обогащение контрагентов из ЕГРЮЛ/чеков + синхронизация денормализованных имён.

ПЕРЕНЕСЕНО (не изменено) из app/routers/contractors.py при разрезании
монолитного роутера (Правило №5, сессия 2026-09-08). Тот же префикс
/api/contractors, регистрируется рядом с contractors.router.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func, text as _text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.contractor import Contractor
from app.auth.jwt import get_current_user
from app.services.contractor_lookup import get_org_contractor_ids

router = APIRouter(prefix="/api/contractors", tags=["contractors"])


def _fill_empty_egrul_requisites(target: Contractor, source: Contractor) -> bool:
    """Дозаполняет пустые реквизиты контрагента из результата ЕГРЮЛ."""
    changed = False
    for field in ("ogrn", "kpp", "address", "org_type", "signatory"):
        val = getattr(source, field, None)
        if val and not getattr(target, field, None):
            setattr(target, field, val)
            changed = True
    return changed


@router.post("/enrich-all-from-egrul")
async def enrich_all_contractors_from_egrul(
    limit: int = Query(50, ge=1, le=500, description="Сколько контрагентов обработать за один запуск"),
    db: AsyncSession = Depends(get_db),
    _user=Depends(get_current_user),
):
    """Phase 26-CCC: bulk backfill.

    Для всех Contractor где name длиннее 80 символов И full_name пустое
    И ИНН задан → попытка ЕГРЮЛ enrich (короткое name в Contractor.name,
    длинное в Contractor.full_name + ОГРН/КПП/адрес/форма/подписант).

    Идемпотентно: не перезаписывает уже заполненные поля.
    Запускать batch'ами через ?limit=N (max 500). Возвращает stats.
    """
    from app.routers.purchase_receipts import _create_or_enrich_contractor_from_receipt

    rows = (await db.execute(
        select(Contractor)
        .where(func.length(Contractor.name) > 80)
        .where(Contractor.full_name.is_(None))
        .where(Contractor.inn.is_not(None))
        .limit(limit)
    )).scalars().all()

    org_contractor_ids = await get_org_contractor_ids(db)
    enriched = 0
    skipped = 0
    failed = 0
    for c in rows:
        try:
            new_c = await _create_or_enrich_contractor_from_receipt(c.inn, c.name, db)
            is_own_org = c.id in org_contractor_ids
            # Применяем смену имени только если ЕГРЮЛ дал более короткое имя и это не своя организация
            if (
                not is_own_org
                and new_c.name
                and new_c.name != c.name
                and len(new_c.name) < len(c.name)
            ):
                # Сохраняем старое длинное в full_name если оно ещё пустое
                if not c.full_name:
                    c.full_name = c.name
                c.name = new_c.name
                # Если ЕГРЮЛ вернул более точное full_name — используем его
                if new_c.full_name:
                    c.full_name = new_c.full_name
                _fill_empty_egrul_requisites(c, new_c)
                enriched += 1
            elif is_own_org:
                changed = False
                if not c.full_name and new_c.full_name:
                    c.full_name = new_c.full_name
                    changed = True
                if _fill_empty_egrul_requisites(c, new_c):
                    changed = True
                if changed:
                    enriched += 1
                else:
                    skipped += 1
            else:
                skipped += 1
        except Exception:
            failed += 1

    # Правило №6: Organization.name — column_property, читающая
    # Contractor.name напрямую; после bulk-правки имён контрагентов
    # организации видят новые значения без отдельной синхронизации.
    await db.commit()
    return {
        "ok": True,
        "enriched": enriched,
        "skipped_no_change": skipped,
        "failed": failed,
        "total_processed": len(rows),
    }


@router.post("/enrich-from-receipts")
async def enrich_contractors_from_receipts(
    limit: int = Query(50, ge=1, le=500, description="Сколько ИНН из чеков обработать за один запуск"),
    db: AsyncSession = Depends(get_db),
    _user=Depends(get_current_user),
):
    """Phase 26-CCC-2: обогащение через ЕГРЮЛ для ВСЕХ контрагентов,
    которые встречаются в PurchaseReceipt.seller_inn.

    Отличия от /enrich-all-from-egrul:
    - Берёт ИНН не из Contractor.inn, а из уникальных PurchaseReceipt.seller_inn.
    - ПЕРЕЗАПИСЫВАЕТ Contractor.name на короткое из ЕГРЮЛ (даже если текущее
      короткое — синхронизируем с актуальным ЕГРЮЛ-значением).
    - Заполняет full_name и остальные пустые поля.
    """
    from app.routers.purchase_receipts import _create_or_enrich_contractor_from_receipt
    from app.models.purchase_receipt import PurchaseReceipt

    # Уникальные ИНН продавцов из чеков
    inns_q = await db.execute(
        select(PurchaseReceipt.seller_inn)
        .where(PurchaseReceipt.seller_inn.is_not(None))
        .distinct()
        .limit(limit)
    )
    inns = [r[0] for r in inns_q.all() if r[0]]

    org_contractor_ids = await get_org_contractor_ids(db)
    enriched = 0
    name_shortened = 0
    not_found = 0
    failed = 0
    for inn in inns:
        try:
            c_row = (await db.execute(
                select(Contractor).where(func.trim(Contractor.inn) == inn.strip()).limit(1)
            )).scalar_one_or_none()
            if not c_row:
                not_found += 1
                continue
            new_c = await _create_or_enrich_contractor_from_receipt(inn, c_row.name, db)
            if not new_c.name:
                failed += 1
                continue
            is_own_org = c_row.id in org_contractor_ids
            # ПЕРЕЗАПИСЫВАЕМ name на короткое из ЕГРЮЛ (Phase 26-CCC-2), кроме собственных организаций
            if not is_own_org and new_c.name != c_row.name:
                # Сохраняем длинное в full_name если оно ещё пустое
                if not c_row.full_name and len(c_row.name) > len(new_c.name):
                    c_row.full_name = c_row.name
                c_row.name = new_c.name
                name_shortened += 1
            # full_name обновляем если ЕГРЮЛ дал более полное (для собственных организаций — только если пусто)
            if new_c.full_name and (
                not c_row.full_name
                or (not is_own_org and len(new_c.full_name) > len(c_row.full_name or ''))
            ):
                c_row.full_name = new_c.full_name
            # Прочие поля — только если пусты
            _fill_empty_egrul_requisites(c_row, new_c)
            enriched += 1
        except Exception:
            failed += 1

    # Правило №6: Organization.name — column_property (Contractor.name),
    # отдельной синхронизации после bulk-обогащения больше не нужно.
    await db.commit()
    return {
        "ok": True,
        "total_inns_from_receipts": len(inns),
        "enriched": enriched,
        "name_shortened": name_shortened,
        "contractor_not_found": not_found,
        "failed": failed,
    }


@router.post("/sync-denormalized-names")
async def sync_denormalized_contractor_names(
    db: AsyncSession = Depends(get_db),
    _user=Depends(get_current_user),
):
    """Phase 26-CCC-3: синхронизировать PurchaseItem.contractor_name
    (denormalized snapshot из чека) с актуальным Contractor.name по contractor_id.

    Нужно после обогащения Contractor.name через ЕГРЮЛ — иначе в UI реестров
    остаются длинные старые имена из чеков, хотя в Contractor уже короткое.
    """
    result = await db.execute(_text("""
        UPDATE purchase_items
        SET contractor_name = c.name
        FROM contractors c
        WHERE purchase_items.contractor_id = c.id
          AND (purchase_items.contractor_name IS DISTINCT FROM c.name)
    """))
    await db.commit()
    return {"ok": True, "updated_rows": result.rowcount}


@router.post("/backfill-from-statements")
async def backfill_contractors_from_statements(
    limit: int = Query(250, ge=1, le=1000, description="Сколько контрагентов из выписок создать/обогатить"),
    db: AsyncSession = Depends(get_db),
    _user=Depends(get_current_user),
):
    """Создаёт контрагентов по ИНН из банковских выписок (bank_payments) с автозаполнением реквизитов из ЕГРЮЛ."""
    from app.models.bank_statement import BankPayment
    from app.services.contractor_auto_create import ensure_contractor_from_inn

    # Находим уникальные ИНН из bank_payments, которых ещё нет в contractors
    subq = select(Contractor.inn).where(Contractor.inn.isnot(None))
    q = (
        select(
            BankPayment.payee_inn,
            func.max(BankPayment.payee_name).label("name"),
            func.max(BankPayment.payee_bik).label("bik"),
            func.max(BankPayment.payee_bank).label("bank"),
            func.max(BankPayment.payee_account).label("account"),
            func.max(BankPayment.payee_kpp).label("kpp"),
        )
        .where(
            BankPayment.payee_inn.isnot(None),
            BankPayment.payee_inn != "",
            BankPayment.payee_inn.notin_(subq),
        )
        .group_by(BankPayment.payee_inn)
        .limit(limit)
    )
    rows = (await db.execute(q)).all()

    created = 0
    failed = 0
    for r in rows:
        try:
            c = await ensure_contractor_from_inn(
                r.payee_inn,
                r.name,
                db,
                bik=r.bik,
                bank_name=r.bank,
                account=r.account,
                kpp=r.kpp,
            )
            if c:
                created += 1
                # Обновляем matched_contractor_id на bank_payments
                await db.execute(
                    _text("UPDATE bank_payments SET matched_contractor_id = :cid WHERE payee_inn = :inn AND matched_contractor_id IS NULL"),
                    {"cid": c.id, "inn": r.payee_inn},
                )
        except Exception:
            failed += 1

    await db.commit()
    return {
        "ok": True,
        "total_missing_processed": len(rows),
        "created_contractors": created,
        "failed": failed,
    }

