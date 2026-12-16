"""Recompute PurchaseItem/ContractItem/acceptance_docs state from a purchase's
receipts, plus the exact-duplicate cleanup it depends on.

Split out of app/routers/purchase_receipts.py (Правило №5, сессия 2026-09-08).

Historical import path app.routers.purchase_receipts re-exports
_recompute_from_receipts_core (used by purchases.py and diag.py).
"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt
from app.services import acceptance_docs as _acc_docs
from app.services.item_contractor import set_item_contractor
from app.services.item_amounts import line_total
from app.services.receipts_creation import _create_or_enrich_contractor_from_receipt
from app.services.receipts_parsing import (
    _extract_items,
    _items_match_score,
    _merge_duplicate_receipt_items,
    _nds_code_to_rate_str,
)
from app.services.receipts_recompute_helpers import (
    _compute_purchase_snapshot_hash,
    _dedup_contract_items_exact,
    _dedup_purchase_items_core,
    _sync_and_relink_contract_items,
)
from app.services.receipts_render import _render_receipt_png


async def _recompute_from_receipts_core(purchase_id: int, db: AsyncSession, force: bool = False) -> dict:
    """Idempotent recompute. Returns stats dict. Не кидает HTTPException.

    force=True — байпасит snapshot-hash gate (нужно когда меняется внешняя
    логика парсинга, например НДС-маппинг в phase26-aaa-2, и старые позиции
    нужно перезаполнить из raw_json несмотря на неизменный hash items)."""
    p = await db.get(Purchase, purchase_id)
    if not p:
        return {"ok": False, "reason": "not_found", "items_updated": 0, "files_attached": 0, "acceptance_docs_added": 0}

    # Phase 26-YY: snapshot-hash gate — skip если состояние items+receipts не
    # изменилось с прошлого прогона. Это резко удешевляет повторный GET карточки
    # (без новых чеков/правок) — O(1) SELECT'ов вместо O(N×M×K) fuzzy.
    # При force=True пропускаем проверку (см. docstring выше).
    try:
        current_hash = await _compute_purchase_snapshot_hash(purchase_id, db)
        if not force and p.recompute_snapshot_hash and p.recompute_snapshot_hash == current_hash:
            return {
                "ok": True,
                "skipped": True,
                "reason": "snapshot_unchanged",
                "items_updated": 0,
                "items_autocreated": 0,
                "items_deduplicated": 0,
                "files_attached": 0,
                "acceptance_docs_added": 0,
            }
    except Exception as _hash_e:
        import logging as _lg
        _lg.getLogger(__name__).warning(f"snapshot hash compute failed: {_hash_e}")

    receipts_q = await db.execute(
        select(PurchaseReceipt)
        .where(PurchaseReceipt.purchase_id == purchase_id)
        .order_by(PurchaseReceipt.id.asc())
    )
    receipts = receipts_q.scalars().all()

    if not receipts:
        if p.purchase_method == "advance":
            from decimal import Decimal
            from app.services.purchase_money_writer import recalc_purchase_money
            rem_pi = (await db.execute(
                select(func.count(PurchaseItem.id)).where(PurchaseItem.purchase_id == purchase_id)
            )).scalar() or 0
            if rem_pi == 0:
                await recalc_purchase_money(db, p, items_total=Decimal("0"), force_plan=True)
                p.planned_quantity = 0
            else:
                await recalc_purchase_money(db, p, force_plan=True)
            await db.commit()
        return {"ok": True, "message": "Чеков нет — нечего пересчитывать", "items_updated": 0, "files_attached": 0, "acceptance_docs_added": 0}

    items_updated = 0
    files_attached = 0
    acceptance_docs_added = 0

    # 1. Покупка-уровень: contractor_id + contract_date + contract_number
    first_receipt = receipts[0]
    if first_receipt.seller_inn and not p.contractor_id:
        # Resolve/create Contractor
        from app.models.contractor import Contractor as _Ctr
        c_row = (await db.execute(
            select(_Ctr).where(_Ctr.inn == first_receipt.seller_inn)
        )).scalar_one_or_none()
        if not c_row:
            # Phase 26-CCC: auto-enrich через ЕГРЮЛ
            c_row = await _create_or_enrich_contractor_from_receipt(
                first_receipt.seller_inn, first_receipt.seller_name, db
            )
            db.add(c_row)
            await db.flush()
        p.contractor_id = c_row.id
    if first_receipt.receipt_datetime and not p.contract_date:
        rd = first_receipt.receipt_datetime
        p.contract_date = rd.date() if hasattr(rd, 'date') else rd
    if first_receipt.fiscal_document_number and not p.contract_number:
        p.contract_number = str(first_receipt.fiscal_document_number)

    # 2. Items-уровень: Phase 26-BB per-receipt mapping
    from app.models.purchase_item import PurchaseItem as _PI
    from app.models.contractor import Contractor as _Ctr
    from decimal import Decimal as _Dec

    # Построить map: receipt_id → (contractor_id, inn, name)
    receipt_to_contractor = {}
    for r in receipts:
        if not r.seller_inn:
            continue
        c_row = (await db.execute(
            select(_Ctr).where(_Ctr.inn == r.seller_inn)
        )).scalar_one_or_none()
        if not c_row:
            # Phase 26-CCC: auto-enrich через ЕГРЮЛ
            c_row = await _create_or_enrich_contractor_from_receipt(r.seller_inn, r.seller_name, db)
            db.add(c_row)
            await db.flush()
        receipt_to_contractor[r.id] = (c_row.id, r.seller_inn, r.seller_name)

    # Phase 26-WW-2 dedup: вынесено в helper _dedup_purchase_items_core (см. ниже).
    # Ключ нормализуется через float+round чтобы Decimal('392') и Decimal('392.00')
    # совпадали.
    _dedup_res = await _dedup_purchase_items_core(purchase_id, db)
    items_deduplicated = _dedup_res.get("deduplicated", 0)

    # Phase 26-WW: если у Purchase УЖЕ есть PurchaseItem (даже legacy без receipt_id),
    # не создавать новые из raw_json — fuzzy match (шаг B ниже) привяжет их к receipt'ам.
    # Иначе получаем дубликаты: 4 legacy + 4 autocreate = 8.
    existing_total = (await db.execute(
        select(func.count()).select_from(_PI).where(_PI.purchase_id == purchase_id)
    )).scalar_one()

    # Phase 26-DD: если в БД для receipt НЕТ привязанных PurchaseItem,
    # но raw_json содержит товары — создать PurchaseItem из raw_json.
    # Это закрывает кейс «чек загружен, items_data не распарсился при импорте».
    items_autocreated = 0
    if not existing_total:
        for r in receipts:
            linked_count = (await db.execute(
                select(_PI).where(_PI.purchase_id == purchase_id, _PI.receipt_id == r.id)
            )).scalars().all()
            if linked_count:
                continue  # уже есть items этого чека
            raw_items = _extract_items(r.raw_json or {})
            if not raw_items:
                continue
            # Прод-инцидент РЕЕ-2026-00962: схлопнуть дубли-строки ВНУТРИ этого
            # чека (r.raw_json одного receipt) ДО создания PurchaseItem — тот
            # же алгоритм, что и в receipts_creation.py (ПРАВИЛО №6). Вызов
            # per-receipt (внутри цикла `for r in receipts`) — одинаковый товар
            # из ДРУГОГО чека сюда не попадает и остаётся отдельной позицией.
            raw_items = _merge_duplicate_receipt_items(raw_items)
            pack = receipt_to_contractor.get(r.id)
            cid, c_inn, c_name = pack if pack else (None, r.seller_inn, r.seller_name)
            for idx, ri in enumerate(raw_items, start=1):
                try:
                    qty = _Dec(str(ri.get('quantity') or 1))
                except Exception:
                    qty = _Dec('1')
                try:
                    price = _Dec(str(ri.get('price') or 0))
                except Exception:
                    price = _Dec('0')
                try:
                    _sum_or_total = ri.get('sum') or ri.get('total')
                    total = _Dec(str(_sum_or_total)) if _sum_or_total is not None else line_total(qty, price)
                except Exception:
                    total = _Dec('0')
                raw_name = (str(ri.get('name') or f"Позиция {idx}"))[:5000]
                _auto_item = _PI(
                    purchase_id=purchase_id,
                    item_name=raw_name,
                    quantity=qty,
                    unit='Штука',
                    unit_price=price,
                    total_price=total,
                    match_confirmed=False,
                    receipt_id=r.id,
                    # Phase 26-fff: fallback на nds-код если vat_rate отсутствует
                    # в raw_json (старые чеки, импортированные ДО маппинга)
                    vat_rate=ri.get('vat_rate') or _nds_code_to_rate_str(ri.get('nds')),
                )
                # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
                set_item_contractor(_auto_item, contractor_id=cid, inn=c_inn, name=c_name)
                db.add(_auto_item)
                items_autocreated += 1
        if items_autocreated:
            await db.flush()

    # Шаг A: items с receipt_id → overwrite contractor если mismatch +
    # backfill vat_rate из nds-кода raw_json (Phase 26-fff)
    linked_items_q = await db.execute(
        select(_PI).where(
            _PI.purchase_id == purchase_id,
            _PI.receipt_id.is_not(None),
        )
    )
    receipt_by_id = {r.id: r for r in receipts}
    for it in linked_items_q.scalars().all():
        pack = receipt_to_contractor.get(it.receipt_id)
        if pack:
            cid, c_inn, c_name = pack
            if it.contractor_id != cid:
                # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
                set_item_contractor(it, contractor_id=cid, inn=c_inn, name=c_name)
                items_updated += 1
        # vat_rate fallback: если NULL — найти соответствующий ri по name fuzzy
        # и поставить из nds-кода
        if not it.vat_rate:
            r = receipt_by_id.get(it.receipt_id)
            if r:
                raw_items = _extract_items(r.raw_json or {})
                best_ri = None
                best_score = 0
                for ri in raw_items:
                    s = _items_match_score(it, ri)
                    if s >= 2 and s > best_score:
                        best_score = s
                        best_ri = ri
                if best_ri:
                    new_rate = best_ri.get('vat_rate') or _nds_code_to_rate_str(best_ri.get('nds'))
                    if new_rate:
                        it.vat_rate = new_rate
                        items_updated += 1

    # Шаг B: items без receipt_id → fuzzy match по raw_json чеков
    unlinked_q = await db.execute(
        select(_PI).where(
            _PI.purchase_id == purchase_id,
            _PI.receipt_id.is_(None),
        )
    )
    unlinked = unlinked_q.scalars().all()
    items_linked_by_fuzzy = 0
    for it in unlinked:
        best_receipt = None
        best_score = 0
        for r in receipts:
            items_list = _extract_items(r.raw_json or {})
            for ri in items_list:
                score = _items_match_score(it, ri)
                if score >= 2 and score > best_score:
                    best_score = score
                    best_receipt = r
        if best_receipt:
            it.receipt_id = best_receipt.id
            pack = receipt_to_contractor.get(best_receipt.id)
            if pack:
                cid, c_inn, c_name = pack
                # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
                set_item_contractor(it, contractor_id=cid, inn=c_inn, name=c_name)
            items_updated += 1
            items_linked_by_fuzzy += 1

    # 3. acceptance_docs + PurchaseFile для каждого receipt
    import os as _os, hashlib as _hashlib
    from app.models.purchase_file import PurchaseFile as _PF
    UPLOAD_DIR = _os.environ.get('UPLOAD_DIR', '/app/uploads')
    existing_docs = list(p.acceptance_docs or [])
    docs_changed = False

    # Phase 27.1.11 / Phase 27.1.12: cleanup pre-existing duplicates в acceptance_docs
    # (по type+number+amount), включая legacy format где type=None но name="Чек"
    # ПРАВИЛО №6 (2026-09-07): дедуп — та же функция, что и backfill 26-ooo
    # (app.services.acceptance_docs.dedup), не собственная копия ключа.
    _deduped_docs = _acc_docs.dedup(existing_docs)
    if len(_deduped_docs) != len(existing_docs):
        docs_changed = True
    existing_docs = _deduped_docs

    # Phase 27.1.11 / Phase 27.1.12: helper — dedup не только по receipt_id,
    # но и по (type/name='Чек'+number+amount), включая legacy format без type
    def _is_existing_doc_for_receipt(rcpt, existing_list):
        fd_num = rcpt.fiscal_document_number
        amt = float(rcpt.total_sum) if rcpt.total_sum is not None else 0
        for d in existing_list:
            # Exact match по receipt_id
            if d.get("receipt_id") == rcpt.id:
                return d
            # Phase 27.1.12: учесть legacy format где type отсутствует но name="Чек"
            is_check_doc = (
                d.get("type") == "Чек"
                or (d.get("type") is None and d.get("name") == "Чек")
            )
            # Fallback: совпадение по (type/name)="Чек"+number+amount (legacy без receipt_id)
            if (
                is_check_doc
                and str(d.get("number") or "") == str(fd_num or "")
                and fd_num
            ):
                try:
                    if abs(float(d.get("amount") or 0) - float(amt or 0)) < 0.01:
                        return d
                except (TypeError, ValueError):
                    return d
        return None

    for r in receipts:
        existing_doc = _is_existing_doc_for_receipt(r, existing_docs)
        if existing_doc is not None:
            # Запись уже есть — обновить receipt_id если нужно
            if not existing_doc.get("receipt_id"):
                existing_doc["receipt_id"] = r.id
                docs_changed = True
            # Проверим file_id
            if not existing_doc.get("file_id"):
                # Попробовать прикрепить файл
                try:
                    png_bytes = _render_receipt_png(r)
                    content_hash = _hashlib.sha256(png_bytes).hexdigest()
                    existing_pf = (await db.execute(
                        select(_PF).where(_PF.purchase_id == purchase_id, _PF.content_hash == content_hash).limit(1)
                    )).scalar_one_or_none()
                    if existing_pf:
                        existing_doc["file_id"] = existing_pf.id
                        docs_changed = True
                    else:
                        dest_dir = _os.path.join(UPLOAD_DIR, str(purchase_id))
                        _os.makedirs(dest_dir, exist_ok=True)
                        receipt_label = f"check_{r.fiscal_document_number or r.id}.png"
                        dest_path = _os.path.join(dest_dir, receipt_label)
                        with open(dest_path, 'wb') as _f:
                            _f.write(png_bytes)
                        pf = _PF(
                            purchase_id=purchase_id,
                            filename=receipt_label,
                            original_name=f"Чек № {r.fiscal_document_number or r.id}.png",
                            filepath=dest_path,
                            mime_type='image/png',
                            size=len(png_bytes),
                            file_type='acceptance_doc',
                            doc_format='scan',
                            content_hash=content_hash,
                            is_active=True,
                        )
                        db.add(pf)
                        await db.flush()
                        existing_doc["file_id"] = pf.id
                        files_attached += 1
                        docs_changed = True
                except Exception:
                    pass
            continue

        # Новая запись
        pf_id = None
        try:
            png_bytes = _render_receipt_png(r)
            content_hash = _hashlib.sha256(png_bytes).hexdigest()
            existing_pf = (await db.execute(
                select(_PF).where(_PF.purchase_id == purchase_id, _PF.content_hash == content_hash).limit(1)
            )).scalar_one_or_none()
            if existing_pf:
                pf_id = existing_pf.id
            else:
                dest_dir = _os.path.join(UPLOAD_DIR, str(purchase_id))
                _os.makedirs(dest_dir, exist_ok=True)
                receipt_label = f"check_{r.fiscal_document_number or r.id}.png"
                dest_path = _os.path.join(dest_dir, receipt_label)
                with open(dest_path, 'wb') as _f:
                    _f.write(png_bytes)
                pf = _PF(
                    purchase_id=purchase_id,
                    filename=receipt_label,
                    original_name=f"Чек № {r.fiscal_document_number or r.id}.png",
                    filepath=dest_path,
                    mime_type='image/png',
                    size=len(png_bytes),
                    file_type='acceptance_doc',
                    doc_format='scan',
                    content_hash=content_hash,
                    is_active=True,
                )
                db.add(pf)
                await db.flush()
                pf_id = pf.id
                files_attached += 1
        except Exception as _e:
            import logging as _lg
            _lg.getLogger(__name__).warning(f"recompute receipt {r.id} png skipped: {_e}")

        existing_docs.append({
            "type": "Чек",
            "number": str(r.fiscal_document_number or ""),
            "date": r.receipt_datetime.date().isoformat() if r.receipt_datetime else None,
            "amount": float(r.total_sum) if r.total_sum is not None else None,
            "source": "receipt",
            "receipt_id": r.id,
            "file_id": pf_id,
        })
        acceptance_docs_added += 1
        docs_changed = True

    if docs_changed:
        _acc_docs.replace_docs(p, existing_docs)

    # Phase 26-II / 27.1.8 / 27.1.12 / РЕЕ-2026-00962: ContractItem sync + relink + exact-dedup
    contract_items_created = await _sync_and_relink_contract_items(purchase_id, p, db)

    # Phase 26-YY: сохранить новый snapshot hash чтобы следующий GET без изменений
    # данных skip'нул всю эту работу.
    try:
        await db.flush()
        new_hash = await _compute_purchase_snapshot_hash(purchase_id, db)
        p.recompute_snapshot_hash = new_hash
    except Exception as _save_e:
        import logging as _lg
        _lg.getLogger(__name__).warning(f"snapshot hash save failed: {_save_e}")

    from app.services.purchase_money_writer import recalc_purchase_money
    await recalc_purchase_money(db, p, force_plan=(p.purchase_method == "advance"))

    await db.commit()
    return {
        "ok": True,
        "purchase_id": purchase_id,
        "receipts_count": len(receipts),
        "items_updated": items_updated,
        "items_linked_by_fuzzy": items_linked_by_fuzzy,
        "items_autocreated": items_autocreated,
        "items_deduplicated": items_deduplicated,
        "contract_items_created": contract_items_created,
        "files_attached": files_attached,
        "acceptance_docs_added": acceptance_docs_added,
    }
