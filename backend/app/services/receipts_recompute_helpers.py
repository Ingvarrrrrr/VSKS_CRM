"""Вспомогательные функции пересчёта чеков (вынесены из receipts_recompute.py
по Правилу №5 < 500 строк).

Содержит:
  - _compute_purchase_snapshot_hash
  - _sync_and_relink_contract_items
  - _dedup_purchase_items_core
  - _dedup_contract_items_exact
"""
import hashlib
import logging
from sqlalchemy import delete as _sa_del, select as _sel, update as _sa_upd
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contract_item import ContractItem
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt

_lg = logging.getLogger(__name__)


async def _compute_purchase_snapshot_hash(purchase_id: int, db: AsyncSession) -> str:
    """Phase 26-YY: SHA-1 от состояния items+receipts закупки.

    Используется как cheap-gate перед запуском fuzzy/autocreate/dedup в
    _recompute_from_receipts_core. Если hash не изменился — пропускаем O(N×M×K).
    """
    items_q = await db.execute(
        _sel(
            PurchaseItem.id,
            PurchaseItem.item_name,
            PurchaseItem.total_price,
            PurchaseItem.receipt_id,
            PurchaseItem.contractor_id,
            PurchaseItem.match_confirmed,
        )
        .where(PurchaseItem.purchase_id == purchase_id)
        .order_by(PurchaseItem.id.asc())
    )
    items_parts = [
        f"i:{r[0]}:{r[1] or ''}:{r[2] or 0}:{r[3] or 0}:{r[4] or 0}:{int(bool(r[5]))}"
        for r in items_q.all()
    ]
    receipts_q = await db.execute(
        _sel(
            PurchaseReceipt.id,
            PurchaseReceipt.fiscal_document_number,
            PurchaseReceipt.total_sum,
            PurchaseReceipt.seller_inn,
        )
        .where(PurchaseReceipt.purchase_id == purchase_id)
        .order_by(PurchaseReceipt.id.asc())
    )
    receipts_parts = [
        f"r:{r[0]}:{r[1] or ''}:{r[2] or 0}:{r[3] or ''}"
        for r in receipts_q.all()
    ]
    payload = "|".join(["render:v2"] + items_parts + receipts_parts)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


async def _sync_and_relink_contract_items(
    purchase_id: int, p: Purchase, db: AsyncSession,
) -> int:
    """Синхронизирует ContractItem для advance-закупок, перепривязывает orphan-строки
    и удаляет буквальные дубли (прод-инцидент РЕЕ-2026-00962)."""
    contract_items_created = 0
    try:
        if p.purchase_method == "advance":
            all_items = (await db.execute(
                _sel(PurchaseItem).where(PurchaseItem.purchase_id == purchase_id)
            )).scalars().all()
            all_existing_ci = (await db.execute(
                _sel(ContractItem).where(ContractItem.purchase_id == purchase_id)
            )).scalars().all()
            item_ids = {x.id for x in all_items}
            for pi in all_items:
                existing_ci = None
                for ci in all_existing_ci:
                    if ci.source_item_id == pi.id:
                        existing_ci = ci
                        break
                if not existing_ci and pi.item_name:
                    for ci in all_existing_ci:
                        if ci.source_item_id is None or ci.source_item_id not in item_ids:
                            if ci.name and ci.name.strip().lower() == pi.item_name.strip().lower():
                                existing_ci = ci
                                break
                if existing_ci:
                    if existing_ci.source_item_id != pi.id:
                        existing_ci.source_item_id = pi.id
                    if existing_ci.contract_id is None and p.contract_id is not None:
                        existing_ci.contract_id = p.contract_id
                    if existing_ci.vat_rate is None and pi.vat_rate:
                        existing_ci.vat_rate = pi.vat_rate
                else:
                    db.add(ContractItem(
                        purchase_id=purchase_id,
                        contract_id=p.contract_id,
                        source_item_id=pi.id,
                        name=pi.item_name or "Позиция",
                        quantity=pi.quantity,
                        unit=pi.unit or "Штука",
                        unit_price=pi.unit_price,
                        total=pi.total_price,
                        vat_rate=pi.vat_rate,
                        match_confirmed=True,
                    ))
                    contract_items_created += 1
            if p.feo_category_id:
                from app.services.advance_auto_plan import sync_advance_auto_plan_items
                await sync_advance_auto_plan_items(
                    all_items, p.feo_category_id, db,
                    note="авансовым отчётом (пересчёт из чеков)",
                )
    except Exception as _ci_exc:
        _lg.warning(f"recompute contract_items autocreate skipped: {_ci_exc}")

    # Phase 27.1.8: inline relink ContractItem.source_item_id после dedup/recreate PI
    try:
        all_ci_for_purchase = (await db.execute(
            _sel(ContractItem).where(ContractItem.purchase_id == purchase_id)
        )).scalars().all()
        current_pi_rows = (await db.execute(
            _sel(PurchaseItem).where(PurchaseItem.purchase_id == purchase_id)
        )).scalars().all()
        current_pi_ids = {pi.id for pi in current_pi_rows}

        ci_to_relink = [
            ci for ci in all_ci_for_purchase
            if ci.source_item_id is None or ci.source_item_id not in current_pi_ids
        ]

        for ci in ci_to_relink:
            candidate = None
            if ci.name:
                for pi in current_pi_rows:
                    if pi.item_name == ci.name:
                        candidate = pi
                        break
            if not candidate and ci.name:
                normalized = ci.name.strip().lower()
                for pi in current_pi_rows:
                    if pi.item_name and pi.item_name.strip().lower() == normalized:
                        candidate = pi
                        break
            if not candidate:
                other_orphans = [c for c in ci_to_relink if c.purchase_id == purchase_id]
                if len(current_pi_rows) == 1 and len(other_orphans) == 1:
                    candidate = current_pi_rows[0]
            if not candidate and ci.quantity is not None and ci.unit_price is not None:
                for pi in current_pi_rows:
                    if pi.quantity == ci.quantity and pi.unit_price == ci.unit_price:
                        candidate = pi
                        break
            if candidate:
                ci.source_item_id = candidate.id
    except Exception as _relink_e:
        _lg.warning(f"recompute inline ci relink skipped: {_relink_e}")

    try:
        _ci_dedup_res = await _dedup_contract_items_exact(purchase_id, db)
        if _ci_dedup_res.get("deduplicated"):
            _lg.info(
                "recompute: удалено %d дублей ContractItem (одинаковые name+qty+price на одну позицию) для закупки #%s",
                _ci_dedup_res["deduplicated"], purchase_id,
            )
    except Exception as _ci_dedup_e:
        _lg.warning(f"recompute contract_items exact-dedup skipped: {_ci_dedup_e}")

    return contract_items_created


async def _dedup_purchase_items_core(purchase_id: int, db: AsyncSession) -> dict:
    """Удаляет точные дубликаты PurchaseItem (name+total+receipt_id), оставляя min(id).
    Идемпотентно. НЕ commit — caller отвечает."""
    def _norm_total(v):
        try:
            return round(float(v or 0), 2)
        except Exception:
            return 0.0

    rows = (await db.execute(
        _sel(PurchaseItem.id, PurchaseItem.item_name, PurchaseItem.total_price, PurchaseItem.receipt_id)
        .where(PurchaseItem.purchase_id == purchase_id)
        .order_by(PurchaseItem.id.asc())
    )).all()
    seen = {}
    ids_to_delete = []
    for r in rows:
        iid, name, total, rid = r
        key = (str(name or "").strip().lower(), _norm_total(total), rid)
        if key in seen:
            ids_to_delete.append(iid)
        else:
            seen[key] = iid
    if not ids_to_delete:
        return {"ok": True, "deduplicated": 0, "kept": len(seen)}
    try:
        await db.execute(
            _sa_upd(ContractItem).where(ContractItem.source_item_id.in_(ids_to_delete)).values(source_item_id=None)
        )
    except Exception:
        pass
    await db.execute(_sa_del(PurchaseItem).where(PurchaseItem.id.in_(ids_to_delete)))
    await db.flush()
    return {"ok": True, "deduplicated": len(ids_to_delete), "kept": len(seen)}


async def _dedup_contract_items_exact(purchase_id: int, db: AsyncSession) -> dict:
    """Удаляет ContractItem-строки, которые указывают на ОДНУ и ту же
    PurchaseItem (тот же ``source_item_id``, не NULL) и при этом ТОЧНО
    совпадают по (name, quantity, unit_price) — оставляет min(id).

    Идемпотентна. НЕ commit — вызывающий (``_recompute_from_receipts_core``)
    отвечает за commit."""
    def _norm(v):
        try:
            return round(float(v or 0), 2)
        except Exception:
            return 0.0

    rows = (await db.execute(
        _sel(
            ContractItem.id,
            ContractItem.source_item_id,
            ContractItem.name,
            ContractItem.quantity,
            ContractItem.unit_price,
        )
        .where(ContractItem.purchase_id == purchase_id, ContractItem.source_item_id.is_not(None))
        .order_by(ContractItem.id.asc())
    )).all()
    seen: dict = {}
    ids_to_delete = []
    for row in rows:
        cid, source_item_id, name, quantity, unit_price = row
        key = (source_item_id, str(name or "").strip().lower(), _norm(quantity), _norm(unit_price))
        if key in seen:
            ids_to_delete.append(cid)
        else:
            seen[key] = cid
    if not ids_to_delete:
        return {"ok": True, "deduplicated": 0, "kept": len(seen)}
    await db.execute(_sa_del(ContractItem).where(ContractItem.id.in_(ids_to_delete)))
    await db.flush()
    return {"ok": True, "deduplicated": len(ids_to_delete), "kept": len(seen)}
