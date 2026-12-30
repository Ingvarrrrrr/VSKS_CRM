"""SSOT синхронизации «PurchaseReceipt ↔ PurchaseItem ↔ PurchaseFile» (ПРАВИЛО №6).

Единая точка для:
  1. Каскадного удаления чека (`delete_receipt_cascade`).
  2. Автоудаления осиротевших чеков после удаления/замены позиций
     (`prune_orphaned_receipts_after_items_change`).
  3. Очистки старых осиротевших `check_*.png` в `purchase_files`
     (`cleanup_orphaned_check_files`).
"""
from __future__ import annotations

import logging
import os
import re
from decimal import Decimal
from typing import Any, Iterable, Optional, Sequence, Set

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contract_item import ContractItem
from app.models.purchase import Purchase
from app.models.purchase_file import PurchaseFile
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt
from app.services.purchase_file_receipts import (
    linked_file_ids_and_names_for_receipt,
    remove_receipt_from_acceptance_docs,
)

logger = logging.getLogger(__name__)

_CHECK_PNG_RE = re.compile(r"^check_.+\.png$", re.IGNORECASE)
_CHECK_FILE_TYPES = ("acceptance_doc", "receipt", "receipt_scan")


def is_check_png_filename(name: Optional[str]) -> bool:
    if not name:
        return False
    return bool(_CHECK_PNG_RE.match(os.path.basename(str(name).replace("\\", "/"))))


def _safe_unlink(filepath: Optional[str]) -> None:
    if not filepath:
        return
    try:
        if os.path.exists(filepath):
            os.remove(filepath)
    except OSError as exc:
        logger.warning("Failed to remove file %s: %s", filepath, exc)


async def cleanup_orphaned_check_files(
    db: AsyncSession,
    purchase: Optional[Purchase],
    *,
    receipts: Optional[Sequence[PurchaseReceipt]] = None,
    keep_file_ids: Optional[Set[int]] = None,
    keep_filepaths: Optional[Set[str]] = None,
) -> list[int]:
    """Удаляет осиротевшие `check_*.png` закупки, не привязанные к живым PurchaseReceipt."""
    pid = getattr(purchase, "id", None)
    if not pid:
        return []
    if receipts is None:
        receipts = (await db.execute(
            select(PurchaseReceipt).where(PurchaseReceipt.purchase_id == pid)
        )).scalars().all()

    pf_rows = (await db.execute(
        select(PurchaseFile).where(
            PurchaseFile.purchase_id == pid,
            or_(PurchaseFile.file_type.in_(_CHECK_FILE_TYPES), PurchaseFile.file_type.is_(None)),
        )
    )).scalars().all()
    check_files = [pf for pf in pf_rows if is_check_png_filename(getattr(pf, "filename", None))]
    if not check_files:
        return []

    live_ids = {r.id for r in receipts if getattr(r, "id", None) is not None}
    active_file_ids: Set[int] = set(keep_file_ids or set())
    matched_rids: Set[int] = set()
    for r in receipts:
        rfid = getattr(r, "file_id", None)
        if rfid is not None:
            active_file_ids.add(int(rfid))
            if getattr(r, "id", None) is not None:
                matched_rids.add(int(r.id))
    for d in (getattr(purchase, "acceptance_docs", None) or []):
        if isinstance(d, dict) and d.get("receipt_id") in live_ids and d.get("file_id") is not None:
            active_file_ids.add(int(d["file_id"]))
            matched_rids.add(int(d["receipt_id"]))

    unmatched_names: Set[str] = set()
    for r in receipts:
        rid = getattr(r, "id", None)
        if rid is not None and int(rid) in matched_rids:
            continue
        _, names = linked_file_ids_and_names_for_receipt(purchase, r)
        unmatched_names.update(n.lower() for n in names)

    protected = {os.path.normpath(p) for p in (keep_filepaths or set()) if p}
    for pf in check_files:
        if pf.id in active_file_ids and getattr(pf, "filepath", None):
            protected.add(os.path.normpath(pf.filepath))

    deleted_ids: list[int] = []
    seen_names: Set[str] = set()
    for pf in check_files:
        if pf.id in active_file_ids:
            continue
        fname = (pf.filename or "").lower()
        if fname in unmatched_names and fname not in seen_names:
            seen_names.add(fname)
            if getattr(pf, "filepath", None):
                protected.add(os.path.normpath(pf.filepath))
            continue
        fp = getattr(pf, "filepath", None)
        await db.delete(pf)
        deleted_ids.append(pf.id)
        if fp and os.path.normpath(fp) not in protected:
            _safe_unlink(fp)
    return deleted_ids


async def delete_receipt_cascade(
    db: AsyncSession,
    purchase: Optional[Purchase],
    receipt: PurchaseReceipt,
    *,
    files_to_delete: Optional[Sequence[PurchaseFile]] = None,
    extra_file_id: Optional[int] = None,
    purchase_id: Optional[int] = None,
    cleanup_disk: bool = True,
    force_recalc: bool = True,
) -> Set[str]:
    """Единая точка каскадного удаления чека (ПРАВИЛО №6)."""
    pid = purchase_id or getattr(purchase, "id", None) or getattr(receipt, "purchase_id", None)
    receipt_id = getattr(receipt, "id", None)
    linked_fids, expected_names = linked_file_ids_and_names_for_receipt(purchase, receipt)
    if extra_file_id is not None:
        linked_fids.add(int(extra_file_id))

    if files_to_delete is None:
        conds = []
        if expected_names:
            conds.append(
                or_(PurchaseFile.file_type.in_(_CHECK_FILE_TYPES), PurchaseFile.file_type.is_(None))
                & PurchaseFile.filename.in_(expected_names)
            )
        if linked_fids:
            conds.append(PurchaseFile.id.in_(linked_fids))
        files_to_delete = (
            (await db.execute(select(PurchaseFile).where(PurchaseFile.purchase_id == pid, or_(*conds)))).scalars().all()
            if (pid and conds) else ()
        )

    del_fids = {getattr(pf, "id", None) for pf in files_to_delete if getattr(pf, "id", None) is not None}
    remove_receipt_from_acceptance_docs(
        purchase, receipt_id, extra_file_id=extra_file_id,
        extra_file_ids=linked_fids | del_fids,
        fiscal_document_number=getattr(receipt, "fiscal_document_number", None),
    )

    filepaths: Set[str] = {fp for pf in files_to_delete if (fp := getattr(pf, "filepath", None))}
    for attr in ("image_path", "filepath"):
        if rp := getattr(receipt, attr, None):
            filepaths.add(rp)
    for pf in files_to_delete:
        await db.delete(pf)

    pi_rows = (await db.execute(
        select(PurchaseItem.id, PurchaseItem.feo_planned_item_id).where(
            PurchaseItem.purchase_id == pid, PurchaseItem.receipt_id == receipt_id,
        )
    )).all()
    pi_ids = [row[0] for row in pi_rows if row[0] is not None]
    fpi_ids = {row[1] for row in pi_rows if len(row) > 1 and row[1] is not None}

    ci_deleted = False
    if pi_ids:
        ci_res = await db.execute(
            delete(ContractItem).where(ContractItem.purchase_id == pid, ContractItem.source_item_id.in_(pi_ids))
        )
        ci_deleted = bool(getattr(ci_res, "rowcount", 0))

    await db.execute(
        delete(PurchaseItem).where(PurchaseItem.purchase_id == pid, PurchaseItem.receipt_id == receipt_id)
    )
    await db.flush()

    if fpi_ids:
        from app.models.feo_planned_item import FeoPlannedItem
        from app.services.plan_autoassign import deactivate_if_orphaned
        for fpi in (await db.execute(select(FeoPlannedItem).where(FeoPlannedItem.id.in_(fpi_ids)))).scalars().all():
            await deactivate_if_orphaned(db, fpi)

    await db.delete(receipt)
    await db.flush()

    if purchase is not None:
        purchase.recompute_snapshot_hash = None
        if pi_ids or force_recalc:
            from app.routers.purchases import TZ_FROZEN_STATUSES
            from app.services.purchase_money_writer import _is_framework_head, recalc_purchase_money
            rem_pi = (await db.execute(select(func.count(PurchaseItem.id)).where(PurchaseItem.purchase_id == pid))).scalar() or 0
            rem_ci = (await db.execute(select(func.count(ContractItem.id)).where(ContractItem.purchase_id == pid))).scalar() or 0
            is_adv = getattr(purchase, "purchase_method", None) == "advance"
            if (ci_deleted or (is_adv and rem_pi == 0)) and rem_ci == 0 and not _is_framework_head(purchase):
                purchase.contract_price = None
            if rem_pi == 0 and (purchase.status not in TZ_FROZEN_STATUSES or is_adv):
                await recalc_purchase_money(db, purchase, items_total=Decimal("0"), force_plan=is_adv)
                purchase.planned_quantity = 0
            else:
                await recalc_purchase_money(db, purchase, force_plan=is_adv)

    if cleanup_disk:
        for fp in filepaths:
            if fp and ((await db.execute(select(func.count(PurchaseFile.id)).where(PurchaseFile.filepath == fp))).scalar() or 0) == 0:
                _safe_unlink(fp)
    return filepaths


def _item_field(item: object, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def is_purchase_item_zeroed(item: object) -> bool:
    """Возвращает True, если позиция приравнена к нулю
    (quantity <= 0, или unit_price <= 0, или total_price <= 0,
    или все три числовых поля не заданы).
    """
    qty = _item_field(item, "quantity")
    price = _item_field(item, "unit_price")
    total = _item_field(item, "total_price")
    if total is None:
        total = _item_field(item, "total")

    qty_d = Decimal(str(qty)) if qty is not None else None
    price_d = Decimal(str(price)) if price is not None else None
    total_d = Decimal(str(total)) if total is not None else None

    if qty_d is not None and qty_d <= Decimal("0"):
        return True
    if price_d is not None and price_d <= Decimal("0"):
        return True
    if total_d is not None and total_d <= Decimal("0"):
        return True
    if qty_d is None and price_d is None and total_d is None:
        return True
    return False


def zeroed_receipt_ids_from_items(items: Iterable[object]) -> Set[int]:
    """Возвращает receipt_id, у которых все позиции в `items` приравнены к нулю."""
    by_receipt: dict[int, list[object]] = {}
    for it in (items or ()):
        rid = _item_field(it, "receipt_id")
        if rid is None:
            continue
        try:
            rid_int = int(rid)
        except (TypeError, ValueError):
            continue
        by_receipt.setdefault(rid_int, []).append(it)
    return {
        rid
        for rid, grp in by_receipt.items()
        if grp and all(is_purchase_item_zeroed(it) for it in grp)
    }


async def prune_orphaned_receipts_after_items_change(
    db: AsyncSession,
    purchase: Optional[Purchase],
    previously_linked_receipt_ids: Iterable[Optional[int]],
) -> list[int]:
    """Удаляет чеки из `previously_linked_receipt_ids`, у которых в закупке не
    осталось позиций (или в авансовом отчёте все их позиции приравнены к нулю).
    """
    pid = getattr(purchase, "id", None)
    prev_ids = {int(rid) for rid in (previously_linked_receipt_ids or ()) if rid is not None}
    if not pid or not prev_ids:
        return []
    is_advance = getattr(purchase, "purchase_method", None) == "advance"
    if is_advance:
        rows = (await db.execute(
            select(
                PurchaseItem.receipt_id,
                PurchaseItem.quantity,
                PurchaseItem.unit_price,
                PurchaseItem.total_price,
            ).where(PurchaseItem.purchase_id == pid, PurchaseItem.receipt_id.in_(prev_ids))
        )).all()
        items_by_receipt: dict[int, list[dict]] = {}
        for rid, qty, price, total in rows:
            if rid is None:
                continue
            items_by_receipt.setdefault(int(rid), []).append({
                "quantity": qty,
                "unit_price": price,
                "total_price": total,
            })
        orphaned_ids = sorted(
            rid
            for rid in prev_ids
            if rid not in items_by_receipt
            or (items_by_receipt[rid] and all(is_purchase_item_zeroed(it) for it in items_by_receipt[rid]))
        )
    else:
        still_linked = set(
            int(r) for r in (await db.execute(
                select(PurchaseItem.receipt_id).where(PurchaseItem.purchase_id == pid, PurchaseItem.receipt_id.in_(prev_ids)).distinct()
            )).scalars().all() if r is not None
        )
        orphaned_ids = sorted(prev_ids - still_linked)
    if not orphaned_ids:
        return []
    orphaned_receipts = (await db.execute(
        select(PurchaseReceipt).where(PurchaseReceipt.purchase_id == pid, PurchaseReceipt.id.in_(orphaned_ids))
    )).scalars().all()
    deleted_ids: list[int] = []
    for rcpt in orphaned_receipts:
        await delete_receipt_cascade(db, purchase, rcpt, purchase_id=pid, cleanup_disk=True, force_recalc=True)
        deleted_ids.append(rcpt.id)
    return deleted_ids
