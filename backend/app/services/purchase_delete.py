"""Cleanup of non-cascading / non-SET-NULL FKs before Purchase deletion (ПРАВИЛО №6).

Единственная точка зачистки ссылок на `purchases.id` перед `db.delete(p)`,
используется через `purchases.delete_purchase_core` для `DELETE /api/purchases/{pid}`,
`DELETE /api/purchases/bulk`, `DELETE /api/wishes/{id}/distribution` и `merge_purchases`.
"""
from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession


async def _cleanup_linked_wishes(pid: int, db: AsyncSession) -> None:
    """Удаляет связанные заявки `Wish`, привязанные только к закупке `pid`.

    Для multi-split заявок (есть другая живая закупка с `Purchase.wish_id == wid`)
    заявка сохраняется — обнуляется лишь `Wish.purchase_id`, если он указывал на `pid`.
    """
    from app.models.product_description_proposal import ProductDescriptionProposal
    from app.models.purchase import Purchase
    from app.models.purchase_item import PurchaseItem
    from app.models.wish import Wish
    from app.models.wish_approval import WishApproval
    from app.models.wish_item import WishItem
    from app.models.wish_member import WishMember

    wish_ids_by_wish = (await db.execute(
        select(Wish.id).where(Wish.purchase_id == pid)
    )).scalars().all()
    purchase_wish_id = (await db.execute(
        select(Purchase.wish_id).where(Purchase.id == pid, Purchase.wish_id.isnot(None))
    )).scalar_one_or_none()
    candidate_wish_ids = set(wish_ids_by_wish)
    if purchase_wish_id is not None:
        candidate_wish_ids.add(purchase_wish_id)

    if not candidate_wish_ids:
        return

    wish_ids_to_delete: list[int] = []
    for wid in sorted(candidate_wish_ids):
        other_purchase_id = (await db.execute(
            select(Purchase.id)
            .where(Purchase.id != pid, Purchase.wish_id == wid)
            .limit(1)
        )).scalar_one_or_none()
        if other_purchase_id is not None:
            await db.execute(
                update(Wish)
                .where(Wish.id == wid, Wish.purchase_id == pid)
                .values(purchase_id=None)
            )
        else:
            wish_ids_to_delete.append(wid)

    if not wish_ids_to_delete:
        return

    # Снимаем обратные ссылки перед удалением Wish / WishItem (в т.ч. для SQLite/legacy БД)
    await db.execute(
        update(Purchase)
        .where(Purchase.id == pid, Purchase.wish_id.in_(wish_ids_to_delete))
        .values(wish_id=None)
    )
    await db.execute(
        update(Purchase)
        .where(Purchase.stopped_wish_id.in_(wish_ids_to_delete))
        .values(stopped_wish_id=None)
    )
    wish_item_ids = list((await db.execute(
        select(WishItem.id).where(WishItem.wish_id.in_(wish_ids_to_delete))
    )).scalars().all())
    if wish_item_ids:
        await db.execute(
            update(PurchaseItem)
            .where(PurchaseItem.wish_item_id.in_(wish_item_ids))
            .values(wish_item_id=None)
        )
        await db.execute(
            update(ProductDescriptionProposal)
            .where(ProductDescriptionProposal.wish_item_id.in_(wish_item_ids))
            .values(wish_item_id=None)
        )
    await db.execute(delete(WishApproval).where(WishApproval.wish_id.in_(wish_ids_to_delete)))
    await db.execute(delete(WishMember).where(WishMember.wish_id.in_(wish_ids_to_delete)))
    await db.execute(delete(WishItem).where(WishItem.wish_id.in_(wish_ids_to_delete)))
    await db.execute(delete(Wish).where(Wish.id.in_(wish_ids_to_delete)))


async def cleanup_purchase_before_delete(
    pid: int, db: AsyncSession, *, delete_linked_wishes: bool = False
) -> None:
    """Обнуляет/удаляет внешние ссылки на `purchases.id`, которые не имеют
    безопасного ON DELETE CASCADE/SET NULL в схеме БД (wishes.purchase_id,
    bank_payments.matched_purchase_id, payments.purchase_id, delivery_items и др.),
    чтобы удаление закупки (в т.ч. авансового отчёта в статусе delivered/paid)
    никогда не падало с IntegrityError / MissingGreenlet (HTTP 500).

    При `delete_linked_wishes=True` (ручное удаление закупки/авансового) также
    удаляет связанные заявки `Wish`, если к ним не привязаны другие живые закупки."""
    from app.models.bank_statement import BankPayment
    from app.models.budget_history import BudgetHistory
    from app.models.delivery_item import DeliveryItem
    from app.models.payment import Payment
    from app.models.purchase import Purchase
    from app.models.task import Task
    from app.models.vehicle_repair import VehicleRepair
    from app.models.wish import Wish

    # 1. Заявки (Wish.purchase_id без ondelete="SET NULL")
    if delete_linked_wishes:
        await _cleanup_linked_wishes(pid, db)
    else:
        await db.execute(
            update(Wish).where(Wish.purchase_id == pid).values(purchase_id=None)
        )

    # 2. Строки банковских выписок и привязанные оплаты (без ondelete в модели)
    linked_bp_ids = set(
        (await db.execute(
            select(Payment.bank_payment_id).where(
                Payment.purchase_id == pid,
                Payment.bank_payment_id.isnot(None),
            )
        )).scalars().all()
    )
    await db.execute(delete(Payment).where(Payment.purchase_id == pid))

    await db.execute(
        update(BankPayment)
        .where(BankPayment.matched_purchase_id == pid)
        .values(matched_purchase_id=None, matched_confirmed=False)
    )
    for bp_id in linked_bp_ids:
        remaining = (await db.execute(
            select(Payment.id).where(Payment.bank_payment_id == bp_id).limit(1)
        )).scalar_one_or_none()
        if remaining is None:
            await db.execute(
                update(BankPayment)
                .where(BankPayment.id == bp_id)
                .values(matched_confirmed=False)
            )

    # 3. Физические поставки (удаляем до ORM db.delete(p), чтобы не триггерить
    # ленивую загрузку / попытку обнулить NOT NULL purchase_id)
    await db.execute(delete(DeliveryItem).where(DeliveryItem.purchase_id == pid))

    # 4. Само-ссылки закупок и прочие nullable FK (для SQLite/legacy БД)
    await db.execute(
        update(Purchase).where(Purchase.parent_purchase_id == pid).values(parent_purchase_id=None)
    )
    await db.execute(
        update(Purchase).where(Purchase.copied_from_purchase_id == pid).values(copied_from_purchase_id=None)
    )
    await db.execute(update(Task).where(Task.purchase_id == pid).values(purchase_id=None))
    await db.execute(update(VehicleRepair).where(VehicleRepair.purchase_id == pid).values(purchase_id=None))
    await db.execute(update(BudgetHistory).where(BudgetHistory.purchase_id == pid).values(purchase_id=None))
    await db.flush()
