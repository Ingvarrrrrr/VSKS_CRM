"""Единый источник истины (Правило №6) для заявок, ожидающих согласования пользователем.

Используется одновременно:
- GET /api/tasks/badges (поле ``wishes_approval``);
- GET /api/approvals/my-pending и /my-pending/count (блок заявок).

Правила отбора для ``user_id``:
1. Строки ``WishApproval`` со статусом ``pending`` и ``WishApproval.user_id == user_id``
   по заявкам со статусом ``submitted`` и ``Wish.stopped_at IS NULL``.
   При ``Wish.approval_mode == "sequential"`` шаг включается только когда у заявки
   нет нижестоящих (``order_num < wa.order_num``) шагов со статусом ``pending``.
2. Заявки со статусом ``submitted`` и ``Wish.stopped_at IS NULL``, где
   ``Wish.assigned_to == user_id``, НО только если у заявки нет активных шагов
   ``WishApproval`` со статусом ``pending`` (на других людей или ещё не
   завершённой цепочки).
3. Фильтрация по ``Wish.org_id`` / ``active_org_id`` / ``get_visible_subsidy_ids``
   намеренно НЕ применяется: если пользователя явно назначили согласующим или
   ответственным, он обязан видеть запрос и счётчик независимо от выбранной
   организации или субсидии.
"""
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.wish import Wish
from app.models.wish_approval import WishApproval


@dataclass(frozen=True)
class PendingWishEntry:
    """Заявка, ожидающая решения пользователя (через шаг цепочки или assigned_to)."""

    wish: Wish
    approval: Optional[WishApproval] = None


async def collect_pending_wish_entries_for_user(
    db: AsyncSession,
    user_id: int,
) -> list[PendingWishEntry]:
    """Возвращает заявки (без дублей по wish.id), ждущие решения ``user_id``."""
    entries: list[PendingWishEntry] = []
    seen_wish_ids: set[int] = set()

    # 1. Явные шаги цепочки WishApproval
    wa_res = await db.execute(
        select(WishApproval, Wish)
        .join(Wish, Wish.id == WishApproval.wish_id)
        .where(
            WishApproval.user_id == user_id,
            WishApproval.status == "pending",
            Wish.status == "submitted",
            Wish.stopped_at.is_(None),
        )
        .order_by(WishApproval.created_at, WishApproval.order_num, WishApproval.id)
    )
    wa_pairs = wa_res.all()

    seq_wish_ids = {
        wish.id
        for _, wish in wa_pairs
        if (wish.approval_mode or "sequential") == "sequential"
    }
    min_pending_order: dict[int, int] = {}
    if seq_wish_ids:
        min_rows = (
            await db.execute(
                select(WishApproval.wish_id, func.min(WishApproval.order_num))
                .where(
                    WishApproval.wish_id.in_(seq_wish_ids),
                    WishApproval.status == "pending",
                )
                .group_by(WishApproval.wish_id)
            )
        ).all()
        min_pending_order = {wid: min_ord for wid, min_ord in min_rows if min_ord is not None}

    for wa, wish in wa_pairs:
        if wish.id in seen_wish_ids:
            continue
        if (wish.approval_mode or "sequential") == "sequential":
            earliest = min_pending_order.get(wish.id)
            if earliest is not None and earliest < wa.order_num:
                continue  # ещё не очередь этого согласующего

        seen_wish_ids.add(wish.id)
        entries.append(PendingWishEntry(wish=wish, approval=wa))

    # 2. Назначенный ответственный (Wish.assigned_to), если у заявки нет
    # активных pending-шагов WishApproval (чтобы не дублировать и не показывать
    # до завершения цепочки на других согласующих).
    has_active_steps = exists(
        select(WishApproval.id).where(
            WishApproval.wish_id == Wish.id,
            WishApproval.status == "pending",
        )
    )
    assigned_res = await db.execute(
        select(Wish)
        .where(
            Wish.status == "submitted",
            Wish.stopped_at.is_(None),
            Wish.assigned_to == user_id,
            ~has_active_steps,
        )
        .order_by(Wish.created_at, Wish.id)
    )
    for wish in assigned_res.scalars().all():
        if wish.id in seen_wish_ids:
            continue
        seen_wish_ids.add(wish.id)
        entries.append(PendingWishEntry(wish=wish, approval=None))

    return entries


async def collect_pending_wish_ids_for_user(db: AsyncSession, user_id: int) -> list[int]:
    """Возвращает id заявок, ожидающих согласования ``user_id``."""
    entries = await collect_pending_wish_entries_for_user(db, user_id)
    return [e.wish.id for e in entries]


async def count_pending_wishes_for_user(db: AsyncSession, user_id: int) -> int:
    """Возвращает количество заявок, ожидающих согласования ``user_id``."""
    return len(await collect_pending_wish_ids_for_user(db, user_id))
