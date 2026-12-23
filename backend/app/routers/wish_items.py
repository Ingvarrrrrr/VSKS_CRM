"""Позиции заявки (WishItem) — точечная правка одной позиции (drag-drop/автосейв).

Вынесено из app/routers/wishes.py (Правило №5, модульность; сессия 2026-09-08,
вторая резка wishes.py по образцу первой — commit 89187a0 — и users.py →
commit ca7b02c) БЕЗ ИЗМЕНЕНИЯ ПОВЕДЕНИЯ.

Путь "/{wish_id}/items/{item_id}" на 2 сегмента длиннее catch-all "/{wish_id}"
из wishes.router — не конфликтует с ним независимо от порядка регистрации
(тот же принцип, что в wish_transitions.py/wish_convert.py/wish_export.py).

Хелперы ядра (_load_wish/_is_saas) вызываются через `wishes_core.<имя>`, не
`from app.routers.wishes import <имя>` — чтобы monkeypatch на ядре (тесты,
если появятся) видели переопределение и здесь тоже (см. докстринг
wish_transitions.py про этот приём).
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.auth.jwt import get_current_user
from app.models.user import User
from app.schemas.wishes import WishItemPatch
from app.routers import wishes as wishes_core
from app.services.wish_item_category_guard import (
    assert_wish_item_category_from_plan,
    detach_mismatched_planned_item,
)
from app.services.payroll_category_guard import assert_no_goods_in_payroll

router = APIRouter(prefix="/api/wishes", tags=["wishes"])


@router.patch("/{wish_id}/items/{item_id}")
async def patch_wish_item(
    wish_id: int,
    item_id: int,
    body: WishItemPatch,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """D-04: Drag-drop target update. Scoped to wish — cannot move items between wishes.

    Returns 409 if wish уже распределена (converted) — read-only.
    Returns 404 if item does not belong to wish_id.

    Владелец (2026-09-04, заявка №55): гейт раньше блокировал перенос уже на статусе
    'approved', хотя /approve-distribution (app/routers/wish_convert.py) на этом
    статусе распределение ещё РАЗРЕШАЕТ — пользователь видел кнопку «Распределить
    и одобрить», но перетащить ничего не мог (409 «уже одобрена»). Статус, после
    которого распределение зафиксировано и правда нельзя менять — 'converted'
    (создались закупки), поэтому гейт здесь приведён в соответствие с
    approve_distribution: draft/submitted/approved — редактируемо, converted —
    только чтение.
    """
    wish = await wishes_core._load_wish(wish_id, db)
    if not wishes_core._is_saas(current_user) and wish.status not in ("draft", "submitted", "approved"):
        raise HTTPException(status_code=409, detail="Заявка уже распределена — редактирование запрещено")
    # Find item BELONGING TO THIS WISH
    item = next((i for i in wish.items if i.id == item_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Позиция не найдена в данной заявке")
    # body.target_column_key may be None (clear) or a non-empty string (override)
    item.target_column_key = body.target_column_key
    # Задача 3 (владелец, 2026-09-20): построчная смена feo_category_id вне
    # drag-drop — необязательное поле, только если реально прислано в теле
    # запроса (model_fields_set), иначе обычный drag-drop (без него) не
    # трогает уже сохранённую категорию позиции.
    if "feo_category_id" in body.model_fields_set:
        _is_adv_item = getattr(wish, "source", None) == "advance_report"
        _old_snapshot = {item.id: (item.feo_category_id, item.feo_planned_item_id)}
        await assert_wish_item_category_from_plan(
            db, item, body.feo_category_id, is_advance_report=_is_adv_item,
        )
        # Правило владельца (22.10.2026, заявка №209), ПРАВИЛО №6 — товар/
        # услугу/работу нельзя переносить в статью ФОТ (см.
        # app.services.payroll_category_guard). После гейта «категория из
        # плана» (выше) — он успевает отказать раньше при конфликте с планом.
        await assert_no_goods_in_payroll(
            db, body.feo_category_id, [{"item_name": item.item_name, "item_type": item.item_type}],
        )
        item.feo_category_id = body.feo_category_id
        if not _is_adv_item:
            await detach_mismatched_planned_item(
                db, item, body.feo_category_id, is_advance_report=_is_adv_item, preserve_auto_created=True,
            )
            from app.services.feo_effective_category import replace_wish_auto_planned_items_on_category_change
            await replace_wish_auto_planned_items_on_category_change(db, wish, _old_snapshot)
        if _is_adv_item:
            from sqlalchemy import select as _sel_pi
            from app.models.purchase_item import PurchaseItem as _AdvPi
            from app.services.advance_wish_sync import apply_wish_item_feo_link_to_purchase_item
            from app.services.advance_auto_plan import sync_advance_auto_plan_items
            _pi_row = (await db.execute(
                _sel_pi(_AdvPi).where(_AdvPi.wish_item_id == item.id).limit(1)
            )).scalar_one_or_none()
            if _pi_row is not None:
                apply_wish_item_feo_link_to_purchase_item(_pi_row, item)
                await sync_advance_auto_plan_items(
                    [_pi_row], wish.feo_category_id, db,
                    note=f"авансовым отчётом (заявка №{wish.id})",
                    per_item_mode=True,
                )
                item.feo_planned_item_id = _pi_row.feo_planned_item_id
                item.feo_category_id = _pi_row.feo_category_id
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "target_column_key": item.target_column_key, "feo_category_id": item.feo_category_id}


# Под-роутеры (Правило №5 — не раздувать ядро этого файла новыми эндпоинтами,
# сессия 2026-09-20, задачи B/D): DELETE .../{wish_id}/distribution («Сбросить
# разбивку», app/routers/wish_distribution_reset.py) и GET .../{wish_id}/
# purchases-board (доска закупок заявки для канбана, app/routers/
# wish_purchases_board.py) — оба на 1 сегмент длиннее catch-all "/{wish_id}"
# ядра wishes.py, не конфликтуют с ним независимо от порядка регистрации (тот
# же принцип, что у "/{wish_id}/items/{item_id}" самого этого файла).
from app.routers.wish_distribution_reset import router as _wish_distribution_reset_router
from app.routers.wish_purchases_board import router as _wish_purchases_board_router

router.include_router(_wish_distribution_reset_router)
router.include_router(_wish_purchases_board_router)
