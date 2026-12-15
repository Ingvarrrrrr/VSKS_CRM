"""Перенос заявки в План закупок и обратно: создание/синхронизация закупок из
позиций заявки, откат из плана, сброс цепочки согласования.

Вынесено из app/routers/wishes.py (Правило №5, модульность; сессия 2026-09-06,
разрезание wishes.py по образцу purchases.py → purchase_ops.py/purchase_*.py)
БЕЗ ИЗМЕНЕНИЯ ПОВЕДЕНИЯ. Это САМЫЙ частый путь, которым ТЗ заявки становится
закупкой — используется из wishes.py (approve_wish/force_wish_status/update_wish/
delete_wish), wish_transitions.py, wish_convert.py, wish_approvals.py (decide) и
app/services/wish_advance_conversion.py.

Сервис НЕ импортирует роутеры на уровне модуля — app/routers/wishes.py
импортирует ИЗ этого файла (_withdraw_wish_from_plan/_reset_approvals/
_distribute_wish_to_purchases) на уровне модуля, поэтому обратный импорт здесь
завёл бы цикл. Хелперы ядра (_is_meaningful_item/_ensure_feo_categories_assigned/
_ensure_needed_dates/_eff_date/_wish_linked_purchases) импортируются ЛЕНИВО
внутри функций — тем же приёмом, каким сам wishes.py лениво тянет
purchases.py/purchase_export.py/purchase_budget.py во избежание цикла
роутер↔роутер.
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.wish_item import WishItem
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.services.item_contractor import set_item_contractor
from app.services.item_forms import item_form_for_purchase_item
from app.services.item_amounts import apply_item_amounts, line_total, effective_vat_on_top, effective_vat_rate
from app.models.purchase_event import PurchaseMember
from app.models.feo_category import FeoCategory
from app.routers.purchase_members import _create_assignment_chat_room
from app.services.feo_plan import assert_tz_not_over_plan, compute_feo_plan_tree
# Владелец (2026-09-02): превышение ТЗ над её КОНКРЕТНОЙ плановой позицией на
# пути «заявка согласуется → закупка создаётся» больше не 409 — вместо отказа
# регистрируется запрос на согласование (см. докстринг модуля, ПОЧЕМУ это не
# правка feo_plan.py и не второй параллельный механизм превышения).
from app.services.tz_excess_approval import collect_tz_over_plan_violations, register_tz_excess_approvals
# Задача владельца (план ancient-prancing-music.md, раздел E, 2026-09-21):
# контроль превышения ПО ТИПУ (товары/услуги) — та же точка вызова, что и ТЗ
# выше (мягкая регистрация ПОСЛЕ создания закупок, см. её докстринг).
from app.services.type_excess_approval import collect_type_excess_violations, register_type_excess_approvals
# _auto_assign_planned_items вынесена в app.services.plan_autoassign (владелец,
# 2026-08-12, «закупка сама становится планом»): нужна ТАКЖЕ из purchases.py для
# закупок, созданных/меняемых в обход заявки. Поведение НЕ менялось при переносе —
# см. полный докстринг в app/services/plan_autoassign.py::auto_assign_planned_items.
# Alias сохраняет имя со старым подчёркиванием — все вызовы ниже по файлу не тронуты.
from app.services.plan_autoassign import (
    auto_assign_planned_items as _auto_assign_planned_items,
    backfill_item_type_from_plan as _backfill_item_type_from_plan,
)
from app.services.item_types import derive_purchase_item_type


async def backfill_wish_items_product_ids(wish_items: list, db: AsyncSession) -> dict:
    """Бэкфилл product_id у legacy WishItem по точному совпадению имени
    (normalize_product_name — Правило №6, см. app/services/product_catalog_match.py).
    Мутирует переданные wish_items in-place (проставляет product_id там, где
    его не было), возвращает normalize_product_name(name) → Product — тот же
    словарь, что `resolve_wish_item_group_key` ниже использует как fallback
    при отсутствующей связи product_id/product.category.

    Вынесено из `_distribute_wish_to_purchases` (единственное место, где этот
    блок раньше жил) — `wish_multi_sync.sync_multi_purchase_from_wish` тоже
    зовёт `resolve_wish_item_group_key` (чтобы определить, к какой из
    НЕСКОЛЬКИХ закупок заявки относится группа новой позиции) и нуждается в
    ТОМ ЖЕ словаре, без второй копии этого запроса к БД (Правило №6).
    """
    from app.services.product_catalog_match import normalize_product_name, find_products_by_normalized_names
    missing = [it for it in wish_items if not it.product_id and (it.item_name or "").strip()]
    name_to_product: dict = {}
    if missing:
        names = {(it.item_name or "").strip() for it in missing}
        name_to_product = await find_products_by_normalized_names(db, names)
        for it in missing:
            hit = name_to_product.get(normalize_product_name(it.item_name))
            if hit:
                it.product_id = hit.id
    return name_to_product


def resolve_wish_item_group_key(it: WishItem, name_to_product: dict) -> str:
    """target_column_key → product.category → name-matched product.category →
    '__uncategorized__'. ЕДИНСТВЕННЫЙ источник группировки позиции заявки по
    колонке (ПРАВИЛО №6) — используется при первом создании закупок
    (`_distribute_wish_to_purchases`, группировка по колонкам канбана) И при
    повторном согласовании заявки, распределённой на НЕСКОЛЬКО закупок
    (`app.services.wish_multi_sync.sync_multi_purchase_from_wish` — чтобы
    определить, в закупку какой группы попадёт новая позиция заявки, ключ
    группы обязан считаться тем же способом, что и при исходном распределении).

    `name_to_product` — normalize_product_name(name) → Product, см.
    `backfill_wish_items_product_ids` выше.
    """
    from app.services.product_catalog_match import normalize_product_name
    if it.target_column_key:
        return it.target_column_key
    if it.product_id and it.product and it.product.category:
        return it.product.category
    hit = name_to_product.get(normalize_product_name(it.item_name))
    if hit and hit.category:
        return hit.category
    return "__uncategorized__"


async def _sync_purchase_from_wish(wish, purchases: list, db: AsyncSession) -> Optional[dict]:
    """Повторное согласование заявки (вернули в черновик/отклонили → поправили →
    согласовали заново) приводит УЖЕ СУЩЕСТВУЮЩУЮ закупку заявки к её текущему
    состоянию — предмет и состав позиций (владелец, план crystalline-soaring-
    heron.md, п.2). Прод-находка: РЕЕ-2026-00898 сохранила предмет заявки №40 на
    момент ПЕРВОГО переноса, хотя заявку потом правили (в т.ч. предмет) и
    согласовывали заново — `_distribute_wish_to_purchases` в ветке «защита от
    дублей» раньше только продвигала статус скрытой закупки, ничего не сверяя.

    Вызывается из `_distribute_wish_to_purchases`/`convert_wish` ТОЛЬКО когда у
    заявки уже есть закупка(и) — по построению это повторный проход. Правка
    wish.items вне пути «вернуть в черновик» заблокирована на статусе 'converted'
    (см. гейт в update_wish), так что к моменту вызова любое расхождение состава —
    легитимная правка, сделанная, пока заявка была НЕ converted; правило «после
    согласования правят в закупке» этим не нарушается.

    len(purchases) == 0 — синхронизировать нечего, возвращает None.
    len(purchases) > 1 — заявка распределена канбаном на НЕСКОЛЬКО закупок
    (split=True, approve_distribution) — раньше (до задачи A, владелец, лист 2
    №2, 2026-09-20) синхронизация здесь не выполнялась вовсе («без сохранённого
    сопоставления группа → закупка синхронизация неоднозначна»), теперь
    сопоставление явное — PurchaseItem.wish_item_id/split_column_key уже несут
    его, см. app.services.wish_multi_sync.sync_multi_purchase_from_wish
    (отдельный файл — Правило №5, этот модуль уже большой).

    Гейт по стадии — тот же принцип и те же тексты, что `_withdraw_wish_from_plan`
    выше: закупка ушла дальше «Плана закупок» (TZ_FROZEN_STATUSES) — состав и
    предмет НЕ трогаются, причина возвращается в `blocked_reason` с номером и
    стадией по-русски (не HTTPException — согласование заявки уже состоялось,
    отказывать в нём из-за стадии закупки владелец не просил).

    Возвращает контракт `purchase_sync` (см. план, зафиксирован для фронта):
    {purchase_id, registry_number, subject_before, subject_after, items_added,
    items_removed, items_changed, items_conflicted, items_kept_manual,
    blocked_reason}. None — нечего/некого синхронизировать (0 или 2+ закупок).
    Commit НЕ делает — это на вызывающем (как и весь _distribute_wish_to_purchases).
    """
    if len(purchases) == 0:
        return None
    if len(purchases) > 1:
        from app.services.wish_multi_sync import sync_multi_purchase_from_wish
        return await sync_multi_purchase_from_wish(wish, purchases, db)
    from app.routers.purchases import TZ_FROZEN_STATUSES
    from app.routers.purchase_export import _STATUS_LABELS
    from app.services.purchase_label import purchase_label
    # Ленивый импорт (во избежание цикла роутер↔сервис, см. докстринг модуля):
    # _is_meaningful_item/_ensure_feo_categories_assigned/_ensure_needed_dates/
    # _eff_date живут в ядре app/routers/wishes.py.
    from app.routers.wishes import (
        _is_meaningful_item,
        _ensure_feo_categories_assigned,
        _ensure_planned_items_assigned,
        _ensure_needed_dates,
        _eff_date,
    )

    p = purchases[0]

    if p.status in TZ_FROZEN_STATUSES:
        label = _STATUS_LABELS.get(p.status, p.status)
        return {
            "purchase_id": p.id,
            "registry_number": p.registry_number,
            "subject_before": p.subject,
            "subject_after": p.subject,
            "items_added": [],
            "items_removed": [],
            "items_changed": [],
            "items_conflicted": [],
            "items_kept_manual": [],
            "blocked_reason": (
                f"Закупка {purchase_label(p)} «{p.subject or p.item_name or ''}» "
                f"уже на стадии «{label}» — обновить предмет и состав из заявки нельзя. "
                "Дальнейшие изменения вносите прямо в закупке."
            ),
        }

    items_res = await db.execute(
        select(WishItem).where(WishItem.wish_id == wish.id).order_by(WishItem.id)
    )
    _all_wish_items = items_res.scalars().all()
    wish_items = [it for it in _all_wish_items if _is_meaningful_item(it)]
    # Дефект 2 (QA): ВСЕ id позиций заявки (включая «незначимые» — пустые
    # заготовки), не только meaningful — по ним отличаем «строка когда-то
    # пришла из заявки» от «заведена вручную прямо в закупке» ниже.
    _all_wish_item_ids = {it.id for it in _all_wish_items}

    # Те же гейты, что при первом переносе (_distribute_wish_to_purchases ниже) —
    # новая/изменившаяся позиция обязана иметь категорию ФЭО и дату потребности
    # прежде чем попасть в закупку.
    await _ensure_feo_categories_assigned(wish, wish_items, db)
    await _ensure_planned_items_assigned(wish, wish_items, db)
    await _ensure_needed_dates(wish, db, wish_items)
    await _auto_assign_planned_items(
        wish_items, wish.feo_category_id, db, note=f"повторным согласованием заявки №{wish.id}",
        per_item_mode=bool(getattr(wish, "feo_per_item", False)),
    )
    # Владелец (2026-09-02): ТЗ дороже своей плановой позиции больше НЕ 409 здесь —
    # согласование заявки не блокируется, превышение регистрируется как запрос на
    # согласование уполномоченным (см. app.services.tz_excess_approval и вызывающий
    # код ниже — _distribute_wish_to_purchases/convert_wish регистрируют запрос
    # ПОСЛЕ этого вызова, используя _tz_excess_violations_sync, ту же схему, что
    # у purchase_sync/excess_warnings). Собранное здесь — НЕ бросает, только копит.
    wish._tz_excess_violations_sync = await collect_tz_over_plan_violations(
        db, wish_items, fallback_category_id=wish.feo_category_id,
    )

    pitems_res = await db.execute(
        select(PurchaseItem).where(PurchaseItem.purchase_id == p.id).order_by(PurchaseItem.id)
    )
    existing_items = pitems_res.scalars().all()

    # Дефект 1 (QA, 2026-08-21): сопоставление «старая позиция закупки → текущая
    # позиция заявки» ДВУХСТУПЕНЧАТО. Ступень 1 — по жёсткой связи wish_item_id
    # (переживает переименование позиции в НЕ-draft статусах заявки — update_wish
    # правит WishItem по id in-place там, см. докстринг функции выше). Ступень 2 —
    # по нормализованному имени (app.services.text_match.normalize, та же
    # функция, что и в plan_autoassign.auto_assign_planned_items) — ТОЛЬКО для
    # позиций закупки, не разобранных на ступени 1 (правка в статусе 'draft' идёт
    # «удалить все WishItem → создать заново» — id теряются целиком, имя остаётся
    # единственным якорем). Без ступени 1 переименование позиции читалось как
    # «удалить строку закупки → создать новую» и стирало ручные поля закупки
    # (contractor_id/contractor_name/contractor_inn/receipt_id/match_confirmed/
    # final_unit_price и пр.) — тот самый дефект.
    from app.services.text_match import normalize as _normalize_name

    _existing_by_wid: dict[int, PurchaseItem] = {}
    _unmatched_existing: list[PurchaseItem] = []
    for pi in existing_items:
        if pi.wish_item_id is not None and pi.wish_item_id in _all_wish_item_ids:
            _existing_by_wid[pi.wish_item_id] = pi
        else:
            _unmatched_existing.append(pi)

    _existing_pool: dict[str, list[PurchaseItem]] = {}
    for pi in _unmatched_existing:
        key = _normalize_name(pi.item_name or "")
        _existing_pool.setdefault(key, []).append(pi)

    _wish_contractor_obj = None
    if getattr(wish, 'contractor_id', None):
        from app.models.contractor import Contractor as _Contractor
        _wish_contractor_obj = await db.get(_Contractor, wish.contractor_id)

    items_added: list[dict] = []
    items_removed: list[dict] = []
    items_changed: list[dict] = []
    items_conflicted: list[dict] = []
    items_kept_manual: list[dict] = []
    kept_manual_pis: list[PurchaseItem] = []
    synced_items: list[PurchaseItem] = []

    # ПРАВИЛО №6: обновление полей ОДНОЙ уже сопоставленной пары (pi, wi) —
    # единственный источник этого блока, см. app/services/
    # wish_purchase_item_field_sync.py (вынесено оттуда же, где раньше жил
    # инлайн, — теперь используется И здесь, И в wish_multi_sync.py).
    from app.services.wish_purchase_item_field_sync import sync_purchase_item_fields_from_wish_item

    for wi in wish_items:
        pi = _existing_by_wid.pop(wi.id, None)
        if pi is None:
            _key = _normalize_name(wi.item_name or "")
            _bucket = _existing_pool.get(_key)
            pi = _bucket.pop(0) if _bucket else None
        if pi is None:
            new_pi = PurchaseItem(
                purchase_id=p.id,
                product_id=wi.product_id,
                item_name=wi.item_name,
                item_type=wi.item_type,
                quantity=wi.quantity,
                unit=wi.unit,
                unit_price=wi.unit_price,
                total_price=wi.total_price,
                extra_attrs=getattr(wi, 'extra_attrs', None) or {},  # item-forms-accommodation-transport.md
                item_form=getattr(wi, 'item_form', None),  # «Проживание и питание»
                planned_quantity=wi.quantity,
                planned_unit_price=wi.unit_price,
                planned_total=wi.total_price,
                country_origin=wi.country_origin,
                feo_category_id=wi.feo_category_id,
                feo_planned_item_id=wi.feo_planned_item_id,
                over_plan=getattr(wi, 'over_plan', False),
                needed_date=_eff_date(wish, wi),
                wish_item_id=wi.id,
                vat_rate=getattr(wi, 'vat_rate', None),
                vat_on_top=getattr(wi, 'vat_on_top', None),
                # Владелец (14.10.2026): переносится из WishItem, не выставляется
                # заново — см. app/services/feo_item_lock.py.
                from_plan=getattr(wi, 'from_plan', False),
                # Своё ТЗ позиции (план item-tz-description.md) — переносится как и
                # остальные поля позиции.
                tz_description=getattr(wi, 'tz_description', None),
            )
            # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
            set_item_contractor(new_pi, contractor=_wish_contractor_obj, name=getattr(wish, 'contractor_name', None))
            db.add(new_pi)
            synced_items.append(new_pi)
            items_added.append({
                "name": wi.item_name, "quantity": float(wi.quantity or 0), "amount": float(wi.total_price or 0),
            })
            continue

        _result = sync_purchase_item_fields_from_wish_item(pi, wi, wish)
        if _result["changed_entry"]:
            items_changed.append(_result["changed_entry"])
        items_conflicted.extend(_result["conflicts"])
        synced_items.append(pi)

    # Дефект 2 (QA): позиции закупки, оставшиеся непарными, удаляются ТОЛЬКО
    # если реально пришли из заявки (wish_item_id указывает на позицию ЭТОЙ
    # заявки — включая «незначимые», см. _all_wish_item_ids выше — просто её
    # больше нет среди текущих значимых позиций заявки, автор убрал/обнулил её).
    # Строки, заведённые закупщиком прямо в закупке (wish_item_id пуст или
    # указывает не на эту заявку), НИКОГДА не трогаются — они возвращаются
    # отдельным списком items_kept_manual, чтобы пользователь видел, что они
    # остались, а не решил, что их «забыли».
    # _existing_by_wid, оставшийся непустым после основного цикла (см. .pop()
    # там) — записи, чей wish_item_id указывает на РЕАЛЬНУЮ позицию этой заявки,
    # но она перестала быть «значимой» (обнулена) и в wish_items не попала;
    # по тому же правилу это тоже «пришла из заявки» → в общий проход удаления.
    _leftover_buckets = list(_existing_pool.values()) + [[pi] for pi in _existing_by_wid.values()]
    for _bucket in _leftover_buckets:
        for pi in _bucket:
            if pi.wish_item_id is not None and pi.wish_item_id in _all_wish_item_ids:
                items_removed.append({
                    "name": pi.item_name, "quantity": float(pi.quantity or 0), "amount": float(pi.total_price or 0),
                })
                await db.delete(pi)
            else:
                kept_manual_pis.append(pi)
                items_kept_manual.append({
                    "name": pi.item_name, "quantity": float(pi.quantity or 0), "amount": float(pi.total_price or 0),
                })

    if synced_items:
        await _backfill_item_type_from_plan(synced_items, db)

    _subject_before = p.subject
    title = (wish.title or "").strip() or f"Заявка #{wish.id}"
    p.subject = title
    p.item_name = title
    if wish.subsidy_id:
        p.subsidy_id = wish.subsidy_id
    p.feo_category_id = wish.feo_category_id
    p.feo_per_item = bool(getattr(wish, 'feo_per_item', False))
    p.event_id = getattr(wish, 'event_id', None)
    if getattr(wish, 'executor_id', None):
        p.assigned_user_id = wish.executor_id
    if getattr(wish, 'contractor_id', None) and not p.contractor_id:
        p.contractor_id = wish.contractor_id
    # Форма договора заявки (владелец, 2026-09-15) — тот же принцип, что и у
    # контрагента выше: заполняем ТОЛЬКО пустую форму закупки, никогда не
    # перетираем уже заданную (могла быть выбрана вручную прямо в закупке до
    # повторного согласования). Расхождение форм не проверяется отдельно —
    # закупка остаётся источником истины для СВОИХ позиций (item_form_for_purchase
    # читает p.contract_form, не wish.contract_form).
    if getattr(wish, 'contract_form', None) and not p.contract_form:
        p.contract_form = wish.contract_form
    _derived_item_type = derive_purchase_item_type(
        synced_items + kept_manual_pis,
        wish=wish,
        contract_form=p.contract_form or getattr(wish, 'contract_form', None),
    )
    if _derived_item_type is not None:
        p.item_type = _derived_item_type
    p.vat_mode = getattr(wish, 'vat_mode', None) or 'uniform'
    p.vat_applicable = getattr(wish, 'vat_applicable', None)
    p.vat_rate = getattr(wish, 'vat_rate', None)
    p.vat_exemption_article = getattr(wish, 'vat_exemption_article', None)
    p.tz_vat_on_top = bool(getattr(wish, 'tz_vat_on_top', False))

    await db.flush()

    # ПРАВИЛО №6 (2026-09-05): единственный писатель денежных колонок — p
    # гарантированно не заморожена (ранний return выше по TZ_FROZEN_STATUSES),
    # см. purchase_money_writer.py. Если удалена последняя позиция закупки —
    # явно передаём Decimal("0"), чтобы не оставалась старая сумма.
    from decimal import Decimal as _DecSync
    from app.services.purchase_money_writer import recalc_purchase_money
    _empty_after_remove = bool(items_removed) and not synced_items and not items_kept_manual
    await recalc_purchase_money(db, p, items_total=_DecSync("0") if _empty_after_remove else None)
    if _empty_after_remove:
        p.planned_quantity = 0
    await db.flush()

    return {
        "purchase_id": p.id,
        "registry_number": p.registry_number,
        "subject_before": _subject_before,
        "subject_after": p.subject,
        "items_added": items_added,
        "items_removed": items_removed,
        "items_changed": items_changed,
        "items_conflicted": items_conflicted,
        "items_kept_manual": items_kept_manual,
        "blocked_reason": None,
    }


async def _distribute_wish_to_purchases(wish, db, current_user, purchase_status: str = "work_in_progress", split: bool = True) -> list[int]:
    """Создаёт закупки (status='work_in_progress' — «Ведётся работа») из позиций заявки по группам колонок,
    копирует позиции, добавляет участников и чаты, ставит purchase.wish_id.
    split=False (быстрое одобрение / полное согласование цепочкой): одна закупка со ВСЕМИ позициями,
    без разбиения по категориям — разбиение только при явном распределении через канбан.
    Возвращает список id созданных закупок. Транзакцию/commit НЕ делает — это на вызывающем.
    Защита от дублей: если по заявке уже есть закупки (purchases.wish_id == wish.id) — НИЧЕГО не создаёт и возвращает их id."""
    from sqlalchemy.orm import selectinload as sil
    from app.models.product import Product
    # Ленивый импорт (во избежание цикла роутер↔сервис, см. докстринг модуля):
    # хелперы ядра app/routers/wishes.py.
    from app.routers.wishes import (
        _is_meaningful_item,
        _ensure_feo_categories_assigned,
        _ensure_planned_items_assigned,
        _ensure_needed_dates,
        _eff_date,
    )

    # Защита от дублей: если по заявке уже есть закупки — ничего не создаём,
    # но скрытые до одобрения (status='wishes') продвигаем в целевой статус
    existing = (await db.execute(
        select(Purchase).where(Purchase.wish_id == wish.id)
    )).scalars().all()
    if existing:
        # Авансовый: статус не меняем — закупка живёт в своём статусе независимо.
        # Purchase создаётся РАНЬШЕ самой заявки (purchases.py, ветка is_advance) —
        # обычный путь копирования WishItem → PurchaseItem сюда не доходит, поэтому
        # инвариант «закупки вне плана не бывает» (шаг 3, владелец 2026-08-07)
        # применяем здесь напрямую к PurchaseItem закупки, иначе авансовые отчёты
        # остались бы вне плана навсегда.
        if getattr(wish, 'source', None) == 'advance_report':
            wishes_items_res = await db.execute(
                select(WishItem).where(WishItem.wish_id == wish.id).order_by(WishItem.id)
            )
            wishes_items_all = wishes_items_res.scalars().all()
            items_for_gate = [it for it in wishes_items_all if _is_meaningful_item(it)]
            await _ensure_feo_categories_assigned(wish, items_for_gate, db)

            adv_items_res = await db.execute(
                select(PurchaseItem).where(PurchaseItem.purchase_id.in_([p.id for p in existing]))
                .order_by(PurchaseItem.id)
            )
            adv_items = adv_items_res.scalars().all()
            if adv_items:
                from app.services.advance_auto_plan import sync_advance_auto_plan_items
                from app.services.advance_wish_sync import (
                    apply_wish_header_to_purchase,
                    apply_wish_item_feo_link_to_purchase_item,
                )
                for _adv_p in existing:
                    apply_wish_header_to_purchase(_adv_p, wish)
                _wi_by_id = {wi.id: wi for wi in wishes_items_all}
                for _pi in adv_items:
                    _wi = _wi_by_id.get(_pi.wish_item_id) if _pi.wish_item_id else None
                    if _wi is not None:
                        apply_wish_item_feo_link_to_purchase_item(_pi, _wi)
                        _pi.vat_rate = getattr(_wi, 'vat_rate', None)
                        _pi.vat_on_top = getattr(_wi, 'vat_on_top', None)
                await sync_advance_auto_plan_items(
                    adv_items, wish.feo_category_id, db,
                    note=f"авансовым отчётом (заявка №{wish.id})",
                    per_item_mode=bool(getattr(wish, "feo_per_item", False)),
                )
                for _pi in adv_items:
                    _wi = _wi_by_id.get(_pi.wish_item_id) if _pi.wish_item_id else None
                    if _wi is not None:
                        _wi.feo_planned_item_id = _pi.feo_planned_item_id
                        _wi.feo_category_id = _pi.feo_category_id
                await db.flush()
            # Владелец (02.10.2026, quick-план «Деньги субсидии», шаг 6,
            # авансовый вариант Б): «после ПОСЛЕДНЕГО согласования закупка
            # авансового сразу попадает в статус "Поставлено, не оплачено",
            # минуя plan_schedule/work_in_progress/contracted/ordered» —
            # ОДИН прыжок прямо на 'delivered' (раньше здесь двигали ровно на
            # один шаг вперёд, 2026-09-29: «идёт дальше сам, как обычная
            # заявка» — теперь явно жёстче, директор решает «Оплачено»/
            # «Отказать в оплате» уже САМ на стадии delivered, см.
            # app/services/advance_payment_decision.py и
            # app/routers/purchase_transitions.py /
            # app/routers/purchase_stop.py). Эта ветка выполняется РОВНО в
            # момент финального решения по компаньону (все три вызывающих —
            # decide()/approve_wish()/force_wish_status — зовут
            # _distribute_wish_to_purchases именно в момент полного
            # согласования/конвертации, не раньше).
            #
            # Гейты (обязательные поля, превышение ФЭО/ТЗ/типа) — ТЕ ЖЕ, что
            # и у ручной кнопки, через apply_purchase_status_transition
            # (app/services/purchase_transition_core.py, вынесено из
            # app/routers/purchase_transitions.py::transition_status —
            # ПРАВИЛО №6, второй копии гейтов не заводим): контроль
            # превышения ФЭО/ТЗ/типа срабатывает на ЛЮБОМ forward-переходе
            # (target_idx > current_idx), не завязан на конкретную
            # промежуточную стадию — прыжок через несколько стадий сразу его
            # не обходит. Привязка к плану по каждой позиции чека
            # (advance_auto_plan.py) и зеркалирование субсидии
            # (advance_wish_sync.py::sync_wish_header_from_purchase) тоже не
            # завязаны на стадию — отрабатывают при каждом сохранении
            # закупки/заявки независимо от статуса, см. их докстринги.
            # ContractItem/привязка цены контракта к товару — побочный эффект
            # ИМЕННО стадии 'contracted', которую авансовый теперь не проходит
            # физически; формула факта (feo_plan_fact.py::purchase_item_fact_amount)
            # для статусов 'delivered'/'paid' и так не требует ContractItem —
            # берёт final_total/acceptance_docs/total_price, поэтому пропуск
            # не ломает расчёт (см. FACT_CONFIRMED_STATUSES там).
            #
            # Если гейт отказал — НЕ роняем согласование компаньона: закупка
            # остаётся в 'wishes', причина фиксируется PurchaseEvent, кнопка
            # «→ План закупок» в карточке закупки остаётся для ручного повтора
            # (см. её существующий гейт в purchase_transitions.py:148-171 —
            # компаньон уже approved/converted, значит он его пропустит).
            from app.routers.purchases import STATUS_ORDER as _adv_status_order
            wish._advance_purchase_transition_warning = None
            _adv_delivered_idx = _adv_status_order.index('delivered')
            for _adv_p in existing:
                if _adv_p.status != 'wishes':
                    continue
                _cur_idx = _adv_status_order.index(_adv_p.status)
                _target_status = 'delivered'
                try:
                    from app.services.purchase_transition_core import apply_purchase_status_transition
                    await apply_purchase_status_transition(
                        _adv_p, _adv_p.id, _target_status, current_user, db, _cur_idx, _adv_delivered_idx,
                    )
                except HTTPException as _adv_exc:
                    if _adv_p.status == 'wishes' and purchase_status != 'wishes':
                        _adv_p.status = purchase_status
                    _detail = _adv_exc.detail
                    _reason = _detail if isinstance(_detail, str) else (
                        (_detail or {}).get('message') if isinstance(_detail, dict) else str(_detail)
                    )
                    wish._advance_purchase_transition_warning = (
                        f"Возмещение согласовано, закупка "
                        f"{_adv_p.registry_number or f'№{_adv_p.id}'} переведена в «Ведётся работа», но не в «Поставлено, "
                        f"не оплачено» автоматически: {_reason} Нажмите кнопку перехода в карточке "
                        "закупки после устранения причины."
                    )
                    try:
                        from app.models.purchase_event import PurchaseEvent
                        db.add(PurchaseEvent(
                            purchase_id=_adv_p.id,
                            user_id=getattr(current_user, "id", None),
                            event_type="status_change_blocked",
                            data={"target": _target_status, "reason": _reason},
                        ))
                        await db.flush()
                    except Exception:
                        pass
            return [p.id for p in existing]
        # W2-гейт: проверяем даты и категорию ФЭО ПЕРЕД продвижением скрытых закупок
        # в целевой статус — это тоже момент «попадания в План закупок» (владелец,
        # 2026-08-11): скрытые (status='wishes') закупки ещё не в плане.
        wishes_purchases = [p for p in existing if p.status == "wishes"]
        if wishes_purchases:
            items_res = await db.execute(
                select(WishItem).where(WishItem.wish_id == wish.id).order_by(WishItem.id)
            )
            items_for_gate = [it for it in items_res.scalars().all() if _is_meaningful_item(it)]
            await _ensure_feo_categories_assigned(wish, items_for_gate, db)
            if purchase_status != "wishes":
                await _ensure_planned_items_assigned(wish, items_for_gate, db)
            await _ensure_needed_dates(wish, db, items_for_gate)
        # Синхронизируем состав ДО перевода из 'wishes' в purchase_status,
        # иначе _sync_purchase_from_wish сочтёт закупку уже замороженной (TZ_FROZEN_STATUSES).
        wish._purchase_sync = await _sync_purchase_from_wish(wish, existing, db)
        for p in existing:
            if p.status == "wishes":
                p.status = purchase_status
        wish._tz_excess_approvals = await register_tz_excess_approvals(
            db, getattr(wish, "_tz_excess_violations_sync", []) or [],
            subsidy_id=wish.subsidy_id, current_user=current_user,
            context_label=f"повторное согласование заявки №{wish.id}",
        )
        # Владелец (30.09): «Без ТЗ» — повторное согласование (заявку вернули
        # в черновик, отметили галочку, согласовали заново) обязано перенести
        # флаг на УЖЕ существующую закупку, не только на свежесозданную (см.
        # ветку создания ниже). Только включаем — уже стоящий флаг не снимаем.
        if getattr(wish, 'tz_not_required', False):
            for p in existing:
                if not p.tz_not_required:
                    p.tz_not_required = True
                    p.tz_waived_by_user_id = wish.tz_waived_by_user_id
        return [p.id for p in existing]

    # Preload wish items with products for category resolution
    res = await db.execute(
        select(WishItem)
        .options(sil(WishItem.product))
        .where(WishItem.wish_id == wish.id)
        .order_by(WishItem.id)
    )
    items_full = res.scalars().all()

    # Задача 3: строки-заготовки (без названия и без сумм/количества) — фронт
    # создаёт их заранее для будущего ввода — не должны попадать в План закупок.
    items_full = [it for it in items_full if _is_meaningful_item(it)]

    # Гейт ФЭО (владелец, 2026-08-11): позиция без категории (или со ссылкой на
    # удалённую из справочника) не должна попасть в План закупок — раньше эта же
    # ветка молча обнуляла битую ссылку и создавала закупку без ФЭО (предупреждением
    # postfactum через wish._convert_warning). Именно так реальная заявка №32
    # «Приобретение Пикапов» лишилась категории, а созданная из неё закупка
    # осталась сиротой вне всех планов ФЭО. См. docstring _ensure_feo_categories_assigned.
    await _ensure_feo_categories_assigned(wish, items_full, db)
    if purchase_status != "wishes":
        await _ensure_planned_items_assigned(wish, items_full, db)

    # Backfill product_id + category by item_name for legacy wish_items
    # (created before product_id was persisted on wish_items). Точное
    # совпадение по имени — normalize_product_name (Правило №6, см.
    # app/services/product_catalog_match.py): при дублях каталога с одинаковым
    # именем предпочитает запись с заполненным описанием («сопоставление
    # предпочитает запись с ТЗ», владелец 2026-09-14).
    #
    # find_products_by_normalized_names — НЕ `Product.name.in_(names)`
    # (владелец, 2026-09-16): байтовый предфильтр сравнивал сырые строки ДО
    # normalize_product_name, поэтому позиция с гомоглифом/ё/лишним пробелом
    # никогда не попадала в выборку кандидатов — тот же дефект FISKARS
    # X17/Х17, но именно на пути «заявка → конверсия в закупку», которым
    # владелец реально пользуется. Сужение выборки на стороне БД сохранено —
    # тем же SQL translate(), что и find_exact_product.
    # ПРАВИЛО №6: бэкфилл product_id + resolve_wish_item_group_key — ЕДИНСТВЕННЫЙ
    # источник (вынесены в module-level функции выше — тем же кодом пользуется
    # wish_multi_sync.sync_multi_purchase_from_wish при повторном согласовании
    # заявки, распределённой на несколько закупок).
    name_to_product = await backfill_wish_items_product_ids(items_full, db)

    groups: dict[str, list] = {}
    if split:
        for it in items_full:
            groups.setdefault(resolve_wish_item_group_key(it, name_to_product), []).append(it)
    elif items_full:
        groups["__all__"] = list(items_full)

    if not groups:
        raise HTTPException(status_code=400, detail="Нет позиций для распределения")

    # W2: Гейт обязательности дат потребности при переносе в План закупок.
    # Авансовые пропускаются (тот же принцип, что и в submit_wish/update_wish,
    # см. их комментарии «W2: проверяем плановые даты (авансовые пропускаем)») —
    # раньше эта функция сюда доходила ТОЛЬКО для НЕ-авансовых заявок (авансовый
    # авто-companion всегда имел готовую закупку и уходил в ветку «existing» выше
    # до этой строки); реформация заявки в авансовый отчёт (services/wish_advance_conversion.py)
    # — первый путь, где source == 'advance_report' реально доходит досюда без
    # существующей закупки, и без этого исключения ловил бы гейт, которого для
    # авансовых отчётов нигде больше нет.
    if getattr(wish, 'source', None) != 'advance_report':
        await _ensure_needed_dates(wish, db, items_full)

    # Инвариант «закупки вне плана не бывает» (владелец, 2026-08-07, план
    # zany-fluttering-mountain.md шаг 3): раньше автозаведение плановой позиции
    # срабатывало ТОЛЬКО для over_plan=true — обычная позиция без привязки
    # молча «съедала» план листа, не будучи привязанной ни к какой FeoPlannedItem
    # (отсюда осиротевшие строки в дереве ФЭО). Теперь — КАЖДАЯ позиция без явной
    # привязки (feo_planned_item_id ещё не проставлен — ни автоподбором, ни
    # пользователем) при переносе в План закупок порождает НОВУЮ FeoPlannedItem
    # (или находит существующую по точному совпадению имени — дедуп ниже) и
    # привязывается к ней; над_плановая надбавка (over_plan) сбрасывается — сама
    # позиция становится обычной плановой. Явный выбор пользователя (уже
    # проставленный feo_planned_item_id, в т.ч. подтверждённый матчинг) НЕ
    # перебивается — эти позиции сюда не попадают.
    # Дедуп по (категория, нормализованное имя trim+lower) — как в импорте Excel Ур.5
    # (feo_categories.py), но с нормализацией, т.к. источник — свободный ввод в заявке.
    # Эта ветка недостижима при повторном согласовании: закупки уже существуют, и
    # выполнение уходит в ветку `if existing:` выше, до сюда не доходя (идемпотентность).
    await _auto_assign_planned_items(
        items_full, wish.feo_category_id, db, note=f"заявкой №{wish.id}",
        per_item_mode=bool(getattr(wish, "feo_per_item", False)),
    )

    # Шаг 5 «ТЗ не выше плана» (владелец, 2026-08-07, план zany-fluttering-mountain.md):
    # _distribute_wish_to_purchases — это общий путь создания закупок из заявки
    # (approve_wish, force_wish_status('converted'), сам convert_wish воспроизводит
    # тот же порядок отдельно, см. его код), т.е. САМОЕ частое место, где ТЗ
    # превращается в закупку. Раньше здесь проверялось только превышение бюджета
    # ФЭО (assert_no_unapproved_excess ниже) — позиция дороже своей плановой строки
    # проходила без единого отказа. Порядок трёх шагов ОБЯЗАТЕЛЕН и именно такой:
    #   1) автозаведение (_auto_assign_planned_items выше) — ДО проверки цены,
    #      иначе у большинства позиций feo_planned_item_id ещё пуст и проверять
    #      не с чем (assert_tz_not_over_plan — no-op без плана, любая цена прошла бы);
    #   2) «ТЗ не выше плана» (здесь) — точечная причина отказа по КОНКРЕТНОЙ
    #      позиции (кол-во/цена/сумма), самая частная и понятная формулировка;
    #   3) превышение ФЭО (assert_no_unapproved_excess ниже) — по КАТЕГОРИИ
    #      целиком, уже ПОСЛЕ того как автозаведение нарастило план категории
    #      всеми новыми позициями; это самая общая причина отказа, ей место
    #      последней, чтобы пользователь сначала увидел, какая именно позиция
    #      виновата, а не абстрактное «превышен бюджет категории».
    # over_plan=true — сознательно сверх плана (тот же обход, что и в
    # _sync_wish_items_to_purchases/update_wish/purchases.py) — пропускаем.
    # Владелец (2026-08-17, прод-инцидент РЕЕ-2026-00887): позиции, привязанные
    # к ОДНОЙ и той же плановой позиции, накапливаются в пределах ЭТОЙ заявки
    # (та же группировка, что у assert_tz_batch_not_over_plan) — иначе две строки
    # в сумме превышают план, каждая проходя поодиночке.
    # Владелец (2026-09-02): больше НЕ 409 здесь — «это же заявка согласуется, это
    # согласуется её необходимость... финансист видит, что люди просят, и решает».
    # Собираем нарушения (не бросаем), регистрируем запрос на согласование ПОСЛЕ
    # фактического создания закупок ниже (см. wish._tz_excess_approvals) — тот же
    # порядок, что и у excess_warnings (см. _collect_excess_warnings).
    _tz_violations = await collect_tz_over_plan_violations(
        db, items_full, fallback_category_id=wish.feo_category_id,
    )

    # Владелец (2026-08-12): «Когда заявка идёт с превышением, ... она должна
    # уходить [в закупку], но на закупке должен быть значок, что она заблокирована
    # из-за превышения. Должна быть возможность передвижки, уменьшения». Раньше
    # здесь стоял assert_no_unapproved_excess — согласование заявки, создающее
    # закупки целиком отказывало 409, пока превышение (в т.ч. на ПРЕДКЕ категории)
    # не согласовано или не убрано, и никакого способа перенести/уменьшить позиции
    # ПОСЛЕ создания закупки не было. Теперь action не блокируется — вместо этого
    # ниже, ПОСЛЕ фактического создания закупок (когда план уже вырос), собираем
    # excess_warnings по каждой затронутой категории ФЭО (и её предкам) — см.
    # _collect_excess_warnings. Здесь только группируем позиции по листовой
    # категории (per-item feo_category_id, fallback — категория заявки целиком).
    _cat_items: dict[int, list[dict]] = {}
    for _wi in items_full:
        _cid = _wi.feo_category_id or wish.feo_category_id
        if _cid:
            _cat_items.setdefault(_cid, []).append({
                "name": _wi.item_name, "amount": float(_wi.total_price or 0),
            })

    # Контрагент заявки (владелец, 2026-08-17) — резолвим один раз на всю
    # конвертацию (не per-группу), чтобы название контрагента попало и в
    # PurchaseItem.contractor_name каждой позиции (mirrors purchases.py PUT,
    # см. её докстринг «Phase 26-Z» — тот же паттерн проставления контрагента
    # позициям без своего). Только заполняем — сами позиции только что созданы,
    # перетирать нечего.
    _wish_contractor_obj = None
    if getattr(wish, 'contractor_id', None):
        from app.models.contractor import Contractor as _Contractor
        _wish_contractor_obj = await db.get(_Contractor, wish.contractor_id)

    created_purchase_ids: list[int] = []
    for column_key, items_in_col in groups.items():
        total_nmck = sum(float(i.total_price or 0) for i in items_in_col)
        display_key = "Не определено" if column_key == "__uncategorized__" else column_key
        title = (wish.title or "").strip() or f"Заявка #{wish.id}"
        subject = title if column_key == "__all__" else f"{title} — {display_key}"
        total_qty_grp = sum(float(i.quantity or 0) for i in items_in_col)

        # W2: шапочная delivery_date — если все позиции группы имеют одну дату
        effective_dates = {_eff_date(wish, wi) for wi in items_in_col}
        effective_dates.discard(None)
        group_delivery_date = effective_dates.pop() if len(effective_dates) == 1 else None

        # C1: авансовый отчёт → фиксируем тип; обычная заявка → single
        _is_advance_wish = (getattr(wish, 'source', None) == 'advance_report')
        _purchase_method = 'advance' if _is_advance_wish else 'single'
        _payment_basis_type = 'advance_report' if _is_advance_wish else None
        p = Purchase(
            wish_id=wish.id,
            subsidy_id=wish.subsidy_id,
            feo_category_id=wish.feo_category_id,
            event_id=getattr(wish, 'event_id', None),  # «Мероприятие»
            # Владелец (2026-09-20): «Наименование» дочерней закупки было
            # заголовком заявки целиком (title, у владельца буквально «Всё») —
            # мусорное наследство, раз subject уже несёт нормальный,
            # разбитый по группе текст. item_name = subject (единый источник
            # текста закупки, см. purchase_export.py и OrdersTable.vue, которые
            # оба показывают subject || item_name).
            item_name=subject,
            subject=subject,
            item_type=derive_purchase_item_type(
                items_in_col,
                wish=wish,
                contract_form=getattr(wish, 'contract_form', None),
            ),
            planned_quantity=total_qty_grp or wish.quantity,
            planned_total_price=total_nmck,
            total_nmck=total_nmck,
            nmck=total_nmck,
            status=purchase_status,
            # B1: исполнитель = executor_id (без фолбэка на инициатора)
            assigned_user_id=getattr(wish, 'executor_id', None),
            # B1: служебка «на чьё имя» = assigned_to заявки
            service_note_to_user_id=wish.assigned_to,
            execution_term=getattr(wish, 'execution_deadline', None),  # B-exec
            service_note_text=wish.justification,
            service_note_by=wish.created_by,
            delivery_date=group_delivery_date,  # W2: единая дата для группы
            purchase_method=_purchase_method,
            payment_basis_type=_payment_basis_type,
            feo_per_item=bool(getattr(wish, 'feo_per_item', False)),
            vat_mode=(getattr(wish, 'vat_mode', None) or 'uniform'),
            vat_applicable=getattr(wish, 'vat_applicable', None),
            vat_rate=getattr(wish, 'vat_rate', None),
            vat_exemption_article=getattr(wish, 'vat_exemption_article', None),
            tz_vat_on_top=bool(getattr(wish, 'tz_vat_on_top', False)),  # «НДС сверху» (02.10.2026)
            # Контрагент заявки (владелец, 2026-08-17) — переезжает в закупку,
            # если указан. Purchase свежесозданный (contractor_id ещё пуст) —
            # «не перетирать уже заданное» тут выполняется автоматически.
            contractor_id=getattr(wish, 'contractor_id', None),
            # Форма договора заявки (владелец, 2026-09-15) — тот же принцип,
            # что и у контрагента выше. Purchase свежесозданный — «не перетирать
            # уже заданное» выполняется автоматически.
            contract_form=getattr(wish, 'contract_form', None),
            # Договор заявки (владелец, 12.10.2026, план lazy-swimming-hollerith.md,
            # п.2) — переезжает в закупку тем же принципом, что контрагент/форма
            # договора выше. Purchase свежесозданный, поэтому «не перетирать уже
            # заданное» выполняется автоматически. purchase_contract_type
            # проставляется из самого договора ниже, framework_seq — существующим
            # механизмом (app.routers.purchase_budget._assign_framework_seq).
            contract_id=getattr(wish, 'contract_id', None),
            # Владелец (30.09): «Без ТЗ» — решение согласующего заявки
            # (Wish.tz_not_required/tz_waived_by_user_id, проставляется в
            # wish_transitions.py::approve_wish и wish_approvals.py::decide)
            # переезжает на КАЖДУЮ создаваемую закупку этой заявки — тот же
            # принцип «переносится, если задано», что и у contractor_id/
            # contract_form выше. См. app.services.tz_items.tz_required —
            # единственный гейт, который на это смотрит (ПРАВИЛО №6).
            tz_not_required=bool(getattr(wish, 'tz_not_required', False)),
            tz_waived_by_user_id=(
                getattr(wish, 'tz_waived_by_user_id', None)
                if getattr(wish, 'tz_not_required', False) else None
            ),
        )
        db.add(p)
        await db.flush()  # get p.id
        created_purchase_ids.append(p.id)

        # Договор заявки (владелец, 12.10.2026) — закупка становится заказом
        # этого рамочного договора существующим механизмом framework_seq, не
        # вторая копия нумерации (ПРАВИЛО №6). Срабатывает на каждую из N
        # закупок группы (split=True) — каждая получает свой порядковый номер.
        if p.contract_id:
            from app.models.contract import Contract as _WdContract
            from app.routers.purchase_budget import _assign_framework_seq as _wd_assign_framework_seq
            _wd_contract = await db.get(_WdContract, p.contract_id)
            if _wd_contract:
                p.purchase_contract_type = _wd_contract.contract_type
                await _wd_assign_framework_seq(p, db)

        for wi in items_in_col:
            pi = PurchaseItem(
                purchase_id=p.id,
                product_id=wi.product_id,
                item_name=wi.item_name,
                item_type=wi.item_type,
                quantity=wi.quantity,
                unit=wi.unit,
                unit_price=wi.unit_price,
                total_price=wi.total_price,
                extra_attrs=getattr(wi, 'extra_attrs', None) or {},  # item-forms-accommodation-transport.md
                item_form=getattr(wi, 'item_form', None),  # «Проживание и питание»
                # Снимок плана (Шаг 1 «план ≠ факт»): зафиксировать ТЗ заявки как план
                # позиции ОТДЕЛЬНО от unit_price/total_price (которые дальше могут
                # мутировать при правке цены по итогам закупки) — дерево ФЭО обязано
                # читать planned_*, а не текущую unit_price/total_price.
                planned_quantity=wi.quantity,
                planned_unit_price=wi.unit_price,
                planned_total=wi.total_price,
                country_origin=wi.country_origin,
                feo_category_id=wi.feo_category_id,  # B9: per-item feo
                feo_planned_item_id=wi.feo_planned_item_id,  # расходуем уже запланированную позицию, не задваиваем план
                over_plan=getattr(wi, 'over_plan', False),
                needed_date=_eff_date(wish, wi),  # W2: наследование эффективной даты
                wish_item_id=wi.id,  # W1: hard link to source WishItem
                vat_rate=getattr(wi, 'vat_rate', None),
                vat_on_top=getattr(wi, 'vat_on_top', None),
                # Владелец (14.10.2026): переносится из WishItem, не выставляется
                # заново — см. app/services/feo_item_lock.py.
                from_plan=getattr(wi, 'from_plan', False),
                # Своё ТЗ позиции (план item-tz-description.md) — переносится как и
                # остальные поля позиции.
                tz_description=getattr(wi, 'tz_description', None),
            )
            # Контрагент заявки — на каждую позицию (см. резолв _wish_contractor_obj
            # выше). ПРАВИЛО №6 (группа D5): единственный писатель —
            # item_contractor.set_item_contractor. Если контрагента в справочнике
            # ещё нет — свободный ввод contractor_name (второе поле у Wish, ровно
            # для этого случая).
            set_item_contractor(pi, contractor=_wish_contractor_obj, name=getattr(wish, 'contractor_name', None))
            db.add(pi)
        await db.flush()

        # ПРАВИЛО №6 (2026-09-06): единственный писатель денежных колонок —
        # planned_total_price/total_nmck/nmck выше уже посчитаны как Σ items_in_col
        # (та же арифметика, что recalc_purchase_money даст из только что
        # вставленных PurchaseItem), но проведены МИМО писателя — прогоняем
        # через него, чтобы contract_price/будущие правила централизованно
        # применялись и здесь, а не только там, где это явно вызывалось раньше.
        from app.services.purchase_money_writer import recalc_purchase_money as _recalc_purchase_money_dwtp
        await _recalc_purchase_money_dwtp(db, p)

        # Add wish author as purchase member (viewer role) so they can see the purchase
        if wish.created_by and wish.created_by != current_user.id:
            db.add(PurchaseMember(
                purchase_id=p.id,
                user_id=wish.created_by,
                role="viewer",
                added_by_id=current_user.id,
                consent_pending=False,
            ))
        # Also add assigned_to as member if different from author and current_user
        if wish.assigned_to and wish.assigned_to not in (wish.created_by, current_user.id):
            db.add(PurchaseMember(
                purchase_id=p.id,
                user_id=wish.assigned_to,
                role="viewer",
                added_by_id=current_user.id,
                consent_pending=False,
            ))
        await db.flush()

        # Create chat room per purchase if there is an assignee different from current user
        if wish.assigned_to and wish.assigned_to != current_user.id:
            org_id = getattr(current_user, 'org_id', None) or wish.org_id
            await _create_assignment_chat_room(
                db, current_user.id, wish.assigned_to,
                org_id,
                f"Закупка: {p.subject}",
            )

    if created_purchase_ids and not wish.purchase_id:
        wish.purchase_id = created_purchase_ids[0]

    # После создания закупок (план уже вырос) — собрать предупреждения о
    # превышении вместо блокировки, см. комментарий у _cat_items выше.
    wish._excess_warnings = await _collect_excess_warnings(db, wish.subsidy_id, _cat_items)
    # Владелец (2026-09-02): регистрируем запрос(ы) на согласование превышения ТЗ
    # над плановой позицией (см. _tz_violations выше и app.services.tz_excess_approval) —
    # ПОСЛЕ создания закупок, чтобы список запросов был виден сразу в ответе API.
    wish._tz_excess_approvals = await register_tz_excess_approvals(
        db, _tz_violations, subsidy_id=wish.subsidy_id, current_user=current_user,
        context_label=f"согласование заявки №{wish.id}",
    )
    # Задача владельца (раздел E, 2026-09-21): мягкий контроль превышения ПО
    # ТИПУ (товары/услуги) — те же затронутые категории (_cat_items), тот же
    # момент вызова (после создания закупок).
    wish._type_excess_approvals = []
    if wish.subsidy_id:
        _type_violations = await collect_type_excess_violations(db, wish.subsidy_id, list(_cat_items.keys()))
        if _type_violations:
            wish._type_excess_approvals = await register_type_excess_approvals(
                db, _type_violations, subsidy_id=wish.subsidy_id, current_user=current_user,
                context_label=f"согласование заявки №{wish.id}",
            )

    return created_purchase_ids


async def _collect_excess_warnings(
    db: AsyncSession, subsidy_id: Optional[int], cat_items: dict[int, list[dict]],
) -> list[dict]:
    """Владелец (2026-08-12): «Когда заявка идёт с превышением, ... она должна
    уходить [в закупку], но на закупке должен быть значок, что она заблокирована
    из-за превышения. Должна быть возможность передвижки, уменьшения» — согласование
    заявки больше НЕ блокируется несогласованным превышением плана ФЭО
    (assert_no_unapproved_excess убран из путей создания закупок из заявки, см.
    вызывающий код), а вместо отказа собирает ПРЕДУПРЕЖДЕНИЯ, по одному на каждую
    затронутую категорию ФЭО (включая ПРЕДКОВ — та же цепочка parent_id, что и в
    assert_no_unapproved_excess, но без исключения).

    cat_items — {feo_category_id (лист, куда попала позиция заявки): [{"name","amount"}, ...]}.
    Вызывать ПОСЛЕ того как закупки/позиции уже созданы и flush()-нуты (до
    commit) — иначе compute_feo_plan_tree не увидит новый план и excess будет
    занижен на сумму этого самого действия.

    Возвращает список (дубли по category_id схлопнуты):
      {"category_id", "category_name", "budget", "plan_after", "excess_amount", "items"}
    Пустой список, если превышения нет или category_ids/subsidy_id отсутствуют.
    """
    if not cat_items or not subsidy_id:
        return []
    tree = await compute_feo_plan_tree(db, [subsidy_id])
    if not tree:
        return []

    warnings_by_cat: dict[int, dict] = {}
    for leaf_cid, items in cat_items.items():
        if leaf_cid not in tree or not items:
            continue
        # Цепочка «узел → предки» через parent_id (снизу вверх) — как в
        # assert_no_unapproved_excess, но собираем предупреждения, а не бросаем 409.
        chain_ids: list[int] = []
        cur_id: Optional[int] = leaf_cid
        seen: set[int] = set()
        while cur_id is not None and cur_id not in seen and cur_id in tree:
            seen.add(cur_id)
            chain_ids.append(cur_id)
            cur_id = tree[cur_id]["parent_id"]
        for cid in chain_ids:
            node = tree[cid]
            excess = node.get("excess_over_feo") or node.get("excess_amount") or 0.0
            if excess <= 0.005 or node.get("excess_approved"):
                continue
            entry = warnings_by_cat.get(cid)
            if entry is None:
                cat_row = await db.get(FeoCategory, cid)
                entry = {
                    "category_id": cid,
                    "category_name": cat_row.name if cat_row else f"#{cid}",
                    "budget": node.get("budget"),
                    "plan_after": float((node.get("plan") or 0.0) + (node.get("over") or 0.0)),
                    "excess_amount": float(excess),
                    "items": [],
                }
                warnings_by_cat[cid] = entry
            entry["items"].extend(items)
    return list(warnings_by_cat.values())


async def _sync_wish_items_to_purchases(wish, db: AsyncSession) -> None:
    """УСТАРЕЛО, БОЛЬШЕ НЕ ВЫЗЫВАЕТСЯ (владелец, 2026-08-13): «после согласования
    заявку править нельзя, только в закупке» — единственный вызывающий код
    (_distribute_wish_to_purchases, ветка повторного одобрения уже
    конвертированной заявки) отключён, т.к. правка wish.items теперь
    запрещена на статусе 'converted' (см. гейт в update_wish). Оставлено в
    коде на случай будущего отката решения — НЕ удалять просто так.

    Синхронизирует позиции заявки в связанные закупки (не в TZ_FROZEN_STATUSES).

    Для каждой закупки НЕ в TZ_FROZEN_STATUSES: каждая PurchaseItem с wish_item_id
    находит соответствующий WishItem и копирует item_name/unit/unit_price/quantity/total_price.
    Затем пересчитывает суммы закупки.

    Асимметрия (владелец, 2026-08-07, план zany-fluttering-mountain.md, шаг 5):
    раньше здесь стоял CONTRACTED_STATUSES (contracted/ordered/delivered/paid) —
    на «Ведётся работа» (work_in_progress) правка заявки по-прежнему могла
    двигать цену/кол-во позиции закупки, хотя прямой PATCH той же позиции
    (purchases.py:patch_purchase_item) её уже замораживает по TZ_FROZEN_STATUSES.
    Заморозка ТЗ обходилась правкой заявки. Приведено к одному набору статусов —
    TZ_FROZEN_STATUSES (импорт из purchases.py, локально — во избежание цикла
    роутер↔роутер).
    """
    from app.routers.purchases import TZ_FROZEN_STATUSES as _TZ_FROZEN_STATUSES
    # Ленивый импорт (во избежание цикла роутер↔сервис, см. докстринг модуля).
    from app.routers.wishes import _wish_linked_purchases

    wish_item_map = {wi.id: wi for wi in (wish.items or [])}
    if not wish_item_map:
        return
    purchases = await _wish_linked_purchases(wish.id, db)
    for p in purchases:
        if p.status in _TZ_FROZEN_STATUSES:
            continue
        pitems_res = await db.execute(
            select(PurchaseItem).where(
                PurchaseItem.purchase_id == p.id,
                PurchaseItem.wish_item_id.isnot(None),
            ).order_by(PurchaseItem.id)
        )
        pitems = pitems_res.scalars().all()
        changed = False
        # item-forms-accommodation-transport.md: форма выводится из ЦЕЛЕВОЙ
        # закупки (p), не из заявки — ПО СТРОКЕ (item_form_for_purchase_item),
        # не одна форма на всю закупку («Проживание и питание»).
        for pi in pitems:
            wi = wish_item_map.get(pi.wish_item_id)
            if wi is None:
                continue
            pi.extra_attrs = getattr(wi, 'extra_attrs', None) or {}
            pi.item_form = getattr(wi, 'item_form', None)
            _item_form_sync = item_form_for_purchase_item(p, pi)
            # ПРАВИЛО №6: compute_item_total/apply_item_amounts — единственный
            # писатель total_price (было `(wi.unit_price or 0) * (wi.quantity or 0)`
            # инлайн — тот же дубль формулы, что и в purchase_items_edit.py/wishes.py,
            # см. app/services/item_amounts.py). Для accommodation/transport quantity/
            # unit_price — производные extra_attrs, wi.quantity/unit_price ниже
            # используются ТОЛЬКО для обычной формы и для гейта (приближённо).
            # «НДС сверху» (02.10.2026, тот же дефект, что в purchase_items_edit.py/
            # wishes.py): флаг и ставка строки ЗАКУПКИ (pi), шапка — закупка p
            # (не заявка wi) — позиция синхронизируется В закупку, её же режим
            # (vat_mode/tz_vat_on_top/vat_applicable/vat_rate) и действует.
            _on_top_sync = effective_vat_on_top(pi.vat_on_top, p.tz_vat_on_top, p.vat_mode)
            _rate_sync = effective_vat_rate(pi.vat_rate, p.vat_mode, p.vat_applicable, p.vat_rate)
            _new_qty = wi.quantity
            _new_price = wi.unit_price
            _new_total = (
                apply_item_amounts(pi, _item_form_sync, vat_on_top=_on_top_sync, vat_rate=_rate_sync)
                if _item_form_sync
                else line_total(_new_qty, _new_price, rate=_rate_sync, on_top=_on_top_sync)
            )
            if _item_form_sync:
                _new_qty = pi.quantity
                _new_price = pi.unit_price
            # Шаг 5 «цена ТЗ не выше плановой»: та же позиция, тот же гейт, что и
            # у прямого PATCH — правка через заявку не должна быть лазейкой.
            # over_plan=true — сознательно сверх плана, пропускаем (см. purchases.py).
            if not getattr(wi, 'over_plan', False):
                await assert_tz_not_over_plan(
                    db,
                    feo_planned_item_id=wi.feo_planned_item_id,
                    feo_category_id=wi.feo_category_id,
                    quantity=_new_qty,
                    unit_price=_new_price,
                    total_price=_new_total,
                    item_name=wi.item_name,
                )
            pi.item_name = wi.item_name
            pi.unit = wi.unit
            if not _item_form_sync:
                pi.unit_price = _new_price
                pi.quantity = _new_qty
                pi.total_price = _new_total
            # Снимок плана (Шаг 1): позиция ещё НЕ ушла из плана закупок (проверено
            # выше — p.status not in TZ_FROZEN_STATUSES), поэтому правка заявки
            # по-прежнему двигает и «текущую» цену, и зафиксированный план вместе —
            # план не заморожен, пока закупка не объявлена (Шаг 2).
            pi.planned_quantity = wi.quantity
            pi.planned_unit_price = wi.unit_price
            pi.planned_total = (wi.unit_price or 0) * (wi.quantity or 0)
            pi.feo_category_id = wi.feo_category_id
            pi.feo_planned_item_id = wi.feo_planned_item_id
            pi.over_plan = getattr(wi, 'over_plan', False)
            pi.vat_rate = getattr(wi, 'vat_rate', None)
            pi.vat_on_top = getattr(wi, 'vat_on_top', None)
            changed = True
        if changed:
            # Признак «Товар/Услуга/Работа» (блок 1): наследуется от плановой
            # позиции, если у самой позиции закупки он ещё не задан (уже
            # заполненный — не трогаем).
            await _backfill_item_type_from_plan(pitems, db)
            p.feo_per_item = bool(getattr(wish, 'feo_per_item', False))
            p.vat_mode = getattr(wish, 'vat_mode', None) or 'uniform'
            p.vat_applicable = getattr(wish, 'vat_applicable', None)
            p.vat_rate = getattr(wish, 'vat_rate', None)
            p.vat_exemption_article = getattr(wish, 'vat_exemption_article', None)
            p.tz_vat_on_top = bool(getattr(wish, 'tz_vat_on_top', False))
            await db.flush()
            # ПРАВИЛО №6 (2026-09-05): пересчёт сумм закупки — единственный
            # писатель денежных колонок (см. purchase_money_writer.py). p уже
            # гарантированно не заморожена (проверка `p.status in
            # _TZ_FROZEN_STATUSES: continue` в начале цикла выше), сумму
            # передаём None — писатель сам посчитает Σ purchase_items.total_price.
            from app.services.purchase_money_writer import recalc_purchase_money
            await recalc_purchase_money(db, p)
            await db.flush()


async def _withdraw_wish_from_plan(wish_id: int, db: AsyncSession, *, action_text: str, current_user=None) -> None:
    """Убирает закупки заявки из плана закупок — обратная операция к
    _distribute_wish_to_purchases.

    Жёсткий гейт (владелец, 2026-08-07): если хоть одна связанная закупка ушла
    дальше «Плана закупок» (work_in_progress/contracted/ordered/delivered/paid),
    откат заявки ЗАПРЕЩЁН — HTTPException(409) с перечислением номеров, предметов
    и стадий. Проверка идёт ДО любых мутаций, поэтому при блокировке ни одна
    закупка заявки не трогается (частичного отката не бывает).
    Закупки, оставшиеся в 'plan_schedule' (и только они), возвращаются в скрытый
    статус 'wishes' — не удаляются: сохраняются история, файлы, чаты и связь
    с заявкой; при повторном одобрении гейт вернёт их в план.
    `action_text` — что именно не удаётся сделать («вернуть в черновик»,
    «отклонить», «удалить», ...) — подставляется в текст 409 вызывающей точкой,
    чтобы сообщение звучало по-русски для конкретного действия.
    Commit НЕ делает — это на вызывающем.
    """
    # Ленивый импорт (во избежание цикла роутер↔сервис, см. докстринг модуля).
    from app.routers.wishes import _wish_linked_purchases
    from app.services.wish_access import wish_purchase_delete_blockers
    from app.services.purchase_return_to_wish import ALLOWED_STATUSES as RETURNABLE_TO_WISH_STATUSES
    from app.services.purchase_approval_reset import reset_purchase_approvals

    purchases = await _wish_linked_purchases(wish_id, db)
    # Общая проверка с delete_wish (ПРАВИЛО №6, 29.10.2026) — см.
    # wish_purchase_delete_blockers в app/services/wish_access.py.
    blockers = wish_purchase_delete_blockers(purchases)
    if blockers:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Заявку нельзя {action_text}: закупка " + "; ".join(blockers)
                + ". Сначала отмените её в реестре закупок."
            ),
        )
    changed = False
    for p in purchases:
        if p.status in RETURNABLE_TO_WISH_STATUSES:
            if p.status == "work_in_progress" or p.approval_status is not None:
                await reset_purchase_approvals(p, db, current_user)
            p.status = "wishes"
            changed = True
        # status == 'wishes' и прочие (например 'cancelled') — не трогаем
    if changed:
        await db.flush()


async def _reset_approvals(wish_id: int, db: AsyncSession, keep_user_id: Optional[int] = None) -> None:
    """Сбрасывает решения согласующих цепочки обратно в pending.

    keep_user_id (владелец, 2026-08-19: «нужно, чтобы было видно, кто
    отклонил») — строка ЭТОГО согласующего НЕ трогается: у него остаются
    status='rejected', decided_at, decided_by_user_id, comment, чтобы после
    сброса остальных было видно, кто именно отклонил заявку. Остальные — как
    раньше, в pending."""
    from app.models.wish_approval import WishApproval
    approvals = (await db.execute(
        select(WishApproval).where(WishApproval.wish_id == wish_id)
    )).scalars().all()
    for a in approvals:
        if keep_user_id is not None and a.user_id == keep_user_id:
            continue
        a.status = "pending"
        a.decided_at = None
        a.decided_by_user_id = None
        a.decided_by_username = None
        a.comment = None
    if approvals:
        await db.flush()
