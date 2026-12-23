"""Гейт категории у позиций заявки, привязанных к плановой позиции плана
закупок (владелец, 2026-09-20, задача 3): «категория позиции берётся из
плановой позиции плана закупок — изменить её можно только в плане, до
формирования закупки». Позиция с feo_planned_item_id расходует конкретную
строку плана (app.services.feo_plan_fact.planned_item_consumption) — если её
feo_category_id разойдётся с категорией самой плановой строки, план
(разбивка по категориям ФЭО) и фактический расход считаются по РАЗНЫМ
категориям, что Правило №6 запрещает.

Единственная точка этой проверки (Правило №6) — используется:
  - app.routers.wish_items.py::patch_wish_item — точечная построчная смена
    категории вне полного пересбора состава заявки;
  - app.routers.wishes.py::update_wish — ЦЕЛИКОМ, оба пути:
      * черновик (delete+recreate): payload может прислать НЕСОГЛАСОВАННУЮ
        пару feo_planned_item_id/feo_category_id (например, фронт перетащил
        позицию в другую категорию, но не сбросил старую привязку к плановой
        позиции) — проверяется по каждой входящей позиции при пересборе;
      * non-draft PUT (update in-place по id): раньше смена feo_category_id
        позиции без переприсылки feo_planned_item_id молча переносила/
        отвязывала плановую позицию (см. app.services.plan_autoassign.
        move_or_detach_planned_item). Владелец (22.10.2026, заявка №209)
        отменил это разрешение — тот же 422, не вторая копия правила;
  - app.routers.wish_transitions.py::patch_wish_execution — построчные
    ФЭО-правки согласующего (WishItemFeoPatch): та же отмена молчаливого
    переноса/отвязки (владелец, 22.10.2026, заявка №209) — «категория
    позиции по плану не меняется» действует и для согласующего. MSG_HEADER_LOCKED
    ниже — текст отказа при попытке сменить категорию ШАПКИ заявки, у которой
    ВСЕ позиции по плану (смешанные заявки шапку менять не блокируют).
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_planned_item import FeoPlannedItem
from app.models.wish_item import WishItem
from app.services.feo_item_lock import is_item_feo_locked

CATEGORY_FROM_PLAN_MESSAGE = (
    "Категория позиции берётся из плановой позиции плана закупок — изменить "
    "её можно только в плане, до формирования закупки"
)

# Владелец (22.10.2026, заявка №209): если у заявки ВСЕ позиции — по плану
# (feo_planned_item_id задан у каждой), категорию ШАПКИ менять нельзя вовсе —
# позиции за ней не последуют (sync_items_to_header_category их пропускает),
# смена шапки была бы бессмысленной. Смешанные заявки — шапку менять можно,
# позиции по плану просто останутся в своей категории.
MSG_HEADER_LOCKED = (
    "Категория ФЭО позиций задана планом закупок — у позиций по плану её менять нельзя. "
    "Категорию можно выбрать только у позиций, добавленных вручную, — в строке позиции."
)


def _get_loaded_planned_item(item):
    """Возвращает уже загруженный item.planned_item без ленивого запроса в БД
    (защита от MissingGreenlet в синхронных хелперах/тестах)."""
    try:
        from sqlalchemy import inspect as sa_inspect
        state = sa_inspect(item)
        if "planned_item" in state.unloaded:
            return None
    except Exception:
        pass
    return getattr(item, "planned_item", None)


def is_wish_item_plan_locked(item) -> bool:
    """True — позиция заявки реально загружена из Плана закупок (`from_plan=True`).
    Единственный источник истины (Правило №6) — `feo_item_lock.is_item_feo_locked`,
    ровно как для PurchaseItem. Наличие `feo_planned_item_id` при `from_plan=False`
    (ни автосозданной при согласовании, ни выбранной вручную) категорию ФЭО
    не блокирует."""
    return is_item_feo_locked(item)


def wish_items_all_plan_linked(items, *, is_advance_report: bool = False) -> bool:
    """True — у заявки есть позиции И ВСЕ они заблокированы планом закупок
    (`is_wish_item_plan_locked`, т.е. `from_plan=True`). Пустой список позиций — False.
    Для авансовых отчётов (is_advance_report=True) всегда False."""
    if is_advance_report:
        return False
    items = list(items)
    if not items:
        return False
    return all(is_wish_item_plan_locked(it) for it in items)


async def assert_wish_item_category_from_plan(
    db: AsyncSession, item: WishItem, new_feo_category_id: Optional[int], *, is_advance_report: bool = False,
) -> None:
    """422, если позиция загружена из плана (`from_plan=True`), имеет `feo_planned_item_id`,
    а `new_feo_category_id` отличается от текущей `feo_category_id` этой плановой позиции."""
    if is_advance_report or not is_wish_item_plan_locked(item) or item.feo_planned_item_id is None:
        return
    planned = await db.get(FeoPlannedItem, item.feo_planned_item_id)
    if planned is None:
        return
    if planned.feo_category_id != new_feo_category_id:
        raise HTTPException(status_code=422, detail=CATEGORY_FROM_PLAN_MESSAGE)


async def detach_mismatched_planned_item(
    db: AsyncSession,
    item: WishItem,
    effective_category_id: Optional[int] = None,
    *,
    is_advance_report: bool = False,
    preserve_auto_created: bool = True,
) -> Optional[int]:
    """Если позиция НЕ из плана (`from_plan=False`), не авансовый отчёт и её
    `feo_planned_item_id` относится к другой категории ФЭО, отвязывает его
    (`feo_planned_item_id = None`, `over_plan = False`), чтобы в БД не оставалась
    рассинхронизированная пара `item.feo_category_id != planned_item.feo_category_id`.

    Автосозданные плановые позиции (`auto_created=True`) при `preserve_auto_created=True`
    не сбрасываются здесь — их переносит в новую категорию
    `replace_wish_auto_planned_items_on_category_change`.
    """
    if is_advance_report or is_wish_item_plan_locked(item):
        return None
    fpi_id = getattr(item, "feo_planned_item_id", None)
    if fpi_id is None:
        return None
    planned = await db.get(FeoPlannedItem, fpi_id)
    if planned is not None and preserve_auto_created and getattr(planned, "auto_created", False):
        return None
    cat_id = effective_category_id if effective_category_id is not None else getattr(item, "feo_category_id", None)
    matches = False
    if planned is not None and cat_id is not None:
        if planned.feo_category_id == cat_id:
            matches = True
        elif hasattr(db, "execute"):
            from app.services.purchase_feo_checks import _category_within
            matches = await _category_within(db, planned.feo_category_id, cat_id)
    if not matches:
        item.feo_planned_item_id = None
        if hasattr(item, "over_plan"):
            item.over_plan = False
        return fpi_id
    return None
