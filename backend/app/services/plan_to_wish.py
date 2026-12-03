"""«Из плана — в заявку» (plan-to-wish): один клик на плановой позиции ФЭО
(FeoPlannedItem) заводит заявку (Wish) на её остаток, с подсказками товара из
каталога. Сервисный слой для тонкого роутера app/routers/plan_to_wish.py.

ПРАВИЛО №6 — источники, которые эта логика ЧИТАЕТ, а не пересчитывает заново:
  - остаток плановой позиции — ТОЛЬКО app.services.feo_plan_fact.planned_item_consumption
    (тот же источник, что и GET /feo-planned-items/residuals, GET
    /feo-categories/plan-positions — единственное место, считающее used/used_qty/
    linked_purchase_ids по PurchaseItem.feo_planned_item_id);
  - сопоставление по имени, отбор кандидатов в пул (score покрытия/normalize/
    SCORE_SUGGEST) — ТОЛЬКО app.services.text_match (через
    app.routers.products_match._score_product_candidates, тот же
    SELECT+bulk_match+freshness, что у POST /products/match, не вторая копия);
    порог для "exact" — text_match.is_exact_match (см. там докстринг: полное
    совпадение нормализованных имён ИЛИ score>=SCORE_AUTO с защитой от коротких
    1-2-словных запросов) — строже, чем 'auto' у POST /products/match, который
    is_exact_match не использует и не меняется этой правкой.
  - поле "score", которое видит пользователь (проценты в подсказках
    exact/by_name/by_type) — ТОЛЬКО text_match.similarity (симметричный
    Jaccard по стемам, см. её докстринг: 100% только при полном совпадении
    normalize(имён), не при одностороннем покрытии токенов query, как у
    text_match.score — владелец, 2026-09-21, «100% это не правда» на
    однословный запрос). text_match.score остаётся ТОЛЬКО как фильтр отбора в
    пул by_name (>=SCORE_SUGGEST) — второй формулы "похожести" не заводим.
  - суммы позиций (total_price = quantity × unit_price) — ТОЛЬКО
    app.services.item_amounts.line_total;
  - создание заявки — ТОЛЬКО app.routers.wishes.create_wish (вызывается напрямую с
    готовыми db/current_user/WishCreate — не копия его тела).

by_type — отдельный, сознательно НЕ fuzzy механизм (спецификация задачи): точное
совпадение normalize(Product.product_type) с normalize(имени плановой позиции)
целиком ИЛИ с любым её словом длиной ≥4 после text_match.tokenize. Использует
ту же normalize/tokenize, что и text_match (единая точка нормализации), просто
другое правило сравнения — score кандидата by_type (проценты для пользователя)
считается той же text_match.similarity(...), что и exact/by_name.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feo_planned_item import FeoPlannedItem
from app.models.feo_category import FeoCategory
from app.models.product import Product
from app.models.purchase import Purchase
from app.models.subsidy import Subsidy
from app.services.feo_planned_item_amount import effective_plan_unit_price
from app.services.feo_plan_fact import (
    planned_item_consumption,
    plan_consumption_by_category,
    category_plan_links,
)
from app.services.item_amounts import line_total
from app.services.plan_to_wish_candidates import build_plan_to_wish_candidates  # noqa: F401 — ПРАВИЛО №5/№6 re-export


@dataclass
class PlanToWishItemInput:
    feo_planned_item_id: int
    quantity: Decimal
    product_id: Optional[int] = None
    item_name: Optional[str] = None
    unit_price: Optional[Decimal] = None
    price_source: Optional[str] = None  # 'catalog' | 'plan'


async def build_items_from_plan(
    db: AsyncSession,
    subsidy_id: int,
    items: list[PlanToWishItemInput],
) -> tuple[list[dict], list[str], set[int], Subsidy]:
    """Общая валидация/сборка позиций из плановых позиций ФЭО (Ур.5 ФЭО) —
    единственное место (Правило №6), которое ЧИТАЕТ create_wish_from_plan
    («из плана — в заявку») И app.services.plan_to_purchase.create_purchase_from_plan
    («из плана — сразу в авансовый», владелец 30.09.2026): принадлежность
    плановых позиций субсидии, остаток плана (жёсткий 409 при превышении — И
    на уровне самой FeoPlannedItem, И на уровне листовой категории целиком,
    см. комментарии внутри), сборка item_name/unit/unit_price/total_price/
    item_type. Второй расчёт остатка для авансового пути не заводим.

    item_name: если product выбран — берётся ИЗ ТОВАРА (product.name), иначе
    ИЗ it.item_name как есть (caller обязан прислать что-то осмысленное — для
    заявки фронт всегда даёт выбрать товар (задача 2 plan_to_wish, product_id
    обязателен), для авансового фронт шлёт имя плановой позиции — так товар
    остаётся необязательным без отдельной ветки здесь).

    Возвращает (item_dicts, warnings, categories_used, subsidy). item_dicts —
    словари с ключами product_id/item_name/item_type/quantity/unit/unit_price/
    total_price/feo_category_id/feo_planned_item_id — одинаковые имена полей
    что у WishItem (создание заявки), что у PurchaseItemCreate (создание
    закупки), поэтому caller может передать их как есть в любую из схем."""
    if not items:
        raise HTTPException(422, "Список позиций пуст")

    subsidy = (await db.execute(select(Subsidy).where(Subsidy.id == subsidy_id))).scalar_one_or_none()
    if not subsidy:
        raise HTTPException(404, "Субсидия не найдена")

    planned_ids = [it.feo_planned_item_id for it in items]
    planned_rows = (await db.execute(
        select(FeoPlannedItem, FeoCategory)
        .join(FeoCategory, FeoCategory.id == FeoPlannedItem.feo_category_id)
        .where(FeoPlannedItem.id.in_(planned_ids))
    )).all()
    planned_by_id: dict[int, tuple[FeoPlannedItem, FeoCategory]] = {pi.id: (pi, cat) for pi, cat in planned_rows}

    missing = [pid for pid in planned_ids if pid not in planned_by_id]
    if missing:
        raise HTTPException(404, f"Плановые позиции не найдены: {missing}")

    foreign = [pid for pid, (_pi, cat) in planned_by_id.items() if cat.subsidy_id != subsidy_id]
    if foreign:
        raise HTTPException(
            422,
            f"Плановые позиции {foreign} принадлежат другой субсидии, а не выбранной ({subsidy_id})",
        )

    consumption = await planned_item_consumption(db, planned_ids)

    # Владелец (29.09.2026): план листовой категории ФЭО (kind='plan_position'/
    # 'feo_article' — БЕЗ отдельной FeoPlannedItem, «ручной план») на проде часто
    # уже целиком занят согласованной закупкой напрямую по feo_category_id
    # («Брендвол», «Наградная продукция»). Фронт (usePlanToRequest.ts::
    # materializeSelectedManualPlans) СНАЧАЛА материализует такой лист в новую
    # FeoPlannedItem — но эта новая запись стартует с НУЛЕВЫМ потреблением
    # (planned_item_consumption не видит PurchaseItem.feo_category_id-привязки,
    # только feo_planned_item_id), и без проверки ниже целиком занятый план
    # выглядел бы как полностью свободный. Применяем её ТОЛЬКО когда позиция —
    # ЕДИНСТВЕННАЯ активная FeoPlannedItem своей категории (типичный случай
    # только что материализованного листа целиком, а не одна из нескольких
    # детализированных Ур.5-позиций общей категории) — иначе общий пул
    # «непривязанных» закупок категории вычитался бы из каждой из НЕСКОЛЬКИХ
    # позиций независимо, что задвоило бы вычет (Правило №6 — используем
    # ГОТОВЫЕ plan_consumption_by_category/category_plan_links, тот же
    # источник, что у /plan-tree и /feo-categories/plan-positions для строк
    # kind='plan_position'/'feo_article', второй расчёт остатка не заводим).
    all_category_ids = {cat.id for _pi, cat in planned_by_id.values()}
    fpi_count_rows = (await db.execute(
        select(FeoPlannedItem.feo_category_id, func.count(FeoPlannedItem.id))
        .where(FeoPlannedItem.feo_category_id.in_(all_category_ids))
        .where(FeoPlannedItem.is_active.is_(True))
        .group_by(FeoPlannedItem.feo_category_id)
    )).all()
    fpi_count_by_category = {r[0]: r[1] for r in fpi_count_rows}
    category_unlinked_consumption = await plan_consumption_by_category(
        db, [subsidy_id], exclude_planned_item_linked=True,
    )
    category_links = await category_plan_links(db, list(all_category_ids))

    # Правило владельца (22.10.2026, заявка №209), ПРАВИЛО №6 — дефолт
    # item_type='товар' ниже (когда у плановой позиции/товара каталога тип не
    # задан) сломал бы законную заявку по плановой позиции БЕЗ типа в статье
    # ФОТ (например, «ЗП» — зарплатные выплаты из импорта факта, item_type
    # NULL): позиция получала бы 'товар' и упиралась в payroll_category_guard.
    # Единственный резолвер «категория эффективно ФОТ» — payroll_category_ids
    # (app/services/feo_payroll.py), второй обход дерева здесь не пишем.
    from app.services.feo_payroll import payroll_category_ids as _payroll_category_ids
    _payroll_cat_ids = await _payroll_category_ids(db, [subsidy_id])

    product_ids = [it.product_id for it in items if it.product_id is not None]
    products_by_id: dict[int, Product] = {}
    if product_ids:
        products_by_id = {
            p.id: p for p in (await db.execute(
                select(Product).where(Product.id.in_(product_ids))
            )).scalars().all()
        }

    purchase_ids_all = {pid for c in consumption.values() for pid in (c.get("linked_purchase_ids") or [])}
    purchases_by_id: dict[int, Purchase] = {}
    if purchase_ids_all:
        purchases_by_id = {
            p.id: p for p in (await db.execute(
                select(Purchase).where(Purchase.id.in_(purchase_ids_all))
            )).scalars().all()
        }

    categories_used: set[int] = set()
    item_dicts: list[dict] = []
    warnings: list[str] = []

    for it in items:
        planned, cat = planned_by_id[it.feo_planned_item_id]
        categories_used.add(cat.id)
        product = products_by_id.get(it.product_id) if it.product_id is not None else None

        if product is not None:
            item_name = product.name
        else:
            item_name = (it.item_name or "").strip()
            if not item_name:
                raise HTTPException(
                    422,
                    f"Название позиции обязательно, если товар не выбран из каталога "
                    f"(плановая позиция {planned.id})",
                )

        from app.services.units_okei import normalize_unit as _norm_okei_unit
        raw_unit = (product.unit if product and product.unit else None) or planned.unit or "Штука"
        unit = _norm_okei_unit(raw_unit) or raw_unit or "Штука"

        plan_unit_price = effective_plan_unit_price(planned)
        price_fallback = False
        if it.unit_price is not None:
            unit_price = it.unit_price
        elif it.price_source == "catalog":
            if product is not None and product.price is not None:
                unit_price = product.price
            else:
                unit_price = plan_unit_price
                price_fallback = True
        else:  # price_source == 'plan' (или не передан) — плановая цена
            unit_price = plan_unit_price
        unit_price = unit_price if unit_price is not None else Decimal("0")

        total_price = line_total(it.quantity, unit_price)

        # item_type: собственный тип плановой позиции, иначе item_kind выбранного
        # товара каталога, иначе дефолт 'товар' (create_wish/WishItem дефолт тоже
        # 'товар' — здесь просто не оставляем поле пустым раньше времени).
        # ИСКЛЮЧЕНИЕ (22.10.2026, заявка №209): в статье ФОТ (себя или предок)
        # дефолт НЕ применяется — тип остаётся как есть (обычно None, как у
        # «ЗП» из импорта факта), иначе payroll_category_guard отклонил бы
        # законную заявку по плановой позиции без типа.
        if cat.id in _payroll_cat_ids:
            item_type = planned.item_type or (product.item_kind if product else None)
        else:
            item_type = planned.item_type or (product.item_kind if product else None) or "товар"

        item_dicts.append({
            "product_id": it.product_id,
            "item_name": item_name,
            "item_type": item_type,
            "quantity": it.quantity,
            "unit": unit,
            "unit_price": unit_price,
            "total_price": total_price,
            "feo_category_id": cat.id,
            "feo_planned_item_id": planned.id,
            # Владелец (14.10.2026): позиция ЗАГРУЖЕНА из Плана закупок — ЕДИНСТВЕННОЕ
            # место, где рождается эта пометка для обоих путей, читающих item_dicts
            # (create_wish_from_plan ниже и app.services.plan_to_purchase, ПРАВИЛО №6).
            # См. app/services/feo_item_lock.py — замок категории ФЭО и решение
            # владельца (в): цена этой позиции всегда плановая, выбор товара её не
            # перебивает (см. unit_price выше — уже посчитана плановой/каталожной по
            # price_source, здесь просто фиксируем происхождение строки).
            "from_plan": True,
        })

        if price_fallback:
            warnings.append(f"«{item_name}»: цена каталога не задана — использована плановая цена")

        # Владелец (29.09.2026): позиция, уже целиком (или частично) занятая
        # СОГЛАСОВАННЫМИ закупками (planned_item_consumption — Правило №6, тот
        # же источник, что у residual_quantity в build_plan_to_wish_candidates
        # выше и у /feo-categories/plan-positions), — раньше это было мягким
        # предупреждением (warnings.append), заявка всё равно создавалась.
        # Теперь ЖЁСТКИЙ отказ 409 без обхода: запросить больше остатка нельзя,
        # ни на UI (галочка/лимит поля — FeoLevel5Panel.vue/PlanToRequestRow.vue),
        # ни через API напрямую. Черновики/на согласовании заявок в
        # planned_item_consumption НЕ участвуют (решение владельца 2026-08-17) —
        # эта проверка их не блокирует.
        cons = consumption.get(planned.id, {"used_qty": 0.0, "linked_purchase_ids": []})
        plan_quantity = planned.quantity
        if plan_quantity is not None:
            residual_quantity = max(plan_quantity - Decimal(str(cons["used_qty"] or 0)), Decimal("0"))
            if it.quantity > residual_quantity:
                from app.services.purchase_label import purchase_label as _purchase_label_fmt
                linked_ids = cons.get("linked_purchase_ids") or []
                descr = ", ".join(
                    _purchase_label_fmt(purchases_by_id[pid])
                    for pid in linked_ids
                    if pid in purchases_by_id
                ) or "уже действующей закупке"
                if residual_quantity <= 0:
                    raise HTTPException(
                        409,
                        f"Позиция «{item_name}» уже целиком в {descr} — остаток 0 {unit}",
                    )
                raise HTTPException(
                    409,
                    f"Позиция «{item_name}»: запрошено {it.quantity}, остаток {residual_quantity} {unit} "
                    f"— остальное уже в {descr}",
                )

        # Занятость на уровне ЛИСТОВОЙ КАТЕГОРИИ (см. докстринг выше, batch перед
        # циклом) — только для единственной активной FeoPlannedItem своей
        # категории, чтобы не задвоить вычет с несколькими Ур.5-позициями.
        if fpi_count_by_category.get(cat.id) == 1 and cat.planned_quantity is not None:
            cat_qty = Decimal(str(cat.planned_quantity))
            cat_cons = category_unlinked_consumption.get(cat.id, {"consumed_quantity": 0.0})
            cat_residual = max(cat_qty - Decimal(str(cat_cons.get("consumed_quantity") or 0)), Decimal("0"))
            if it.quantity > cat_residual:
                cat_link = category_links.get(cat.id, {"linked_purchases": []})
                linked_purchases = cat_link.get("linked_purchases") or []
                descr = ", ".join(
                    (lp["registry_number"] or f"№{lp['id']}") for lp in linked_purchases
                ) or "уже действующей закупке"
                if cat_residual <= 0:
                    raise HTTPException(
                        409,
                        f"Позиция «{item_name}» уже целиком в {descr} — остаток 0 {unit}",
                    )
                raise HTTPException(
                    409,
                    f"Позиция «{item_name}»: запрошено {it.quantity}, остаток {cat_residual} {unit} "
                    f"— остальное уже в {descr}",
                )

    return item_dicts, warnings, categories_used, subsidy


async def create_wish_from_plan(
    db: AsyncSession,
    current_user,
    subsidy_id: int,
    title: Optional[str],
    items: list[PlanToWishItemInput],
) -> dict:
    """POST /feo-planned-items/plan-to-wish/create — заводит заявку (Wish) на
    остаток плановых позиций. Валидация/сборка позиций — build_items_from_plan
    выше (Правило №6, тот же источник, что у авансового пути). Создание САМОЙ
    заявки идёт через app.routers.wishes.create_wish (та же функция, что у
    POST /wishes/, вызвана напрямую с готовыми db/current_user/WishCreate) —
    не копия её тела."""
    from app.routers.wishes import create_wish
    from app.schemas.wishes import WishCreate

    item_dicts, warnings, categories_used, subsidy = await build_items_from_plan(db, subsidy_id, items)

    feo_category_id = next(iter(categories_used)) if len(categories_used) == 1 else None
    # Владелец (2026-09-20, блокер): позиции из НЕСКОЛЬКИХ категорий ФЭО —
    # заявка должна открываться в режиме «своя категория у каждого товара»
    # (WishCreate.feo_per_item, то же поле, что и ручное создание заявки),
    # иначе шапка заявки остаётся без категории, а позиции с уже проставленным
    # per-item feo_category_id (см. item_dicts выше) визуально выглядят как
    # ошибка несинхронизированности. Один источник категории каждой позиции —
    # cat.id, посчитанный в цикле выше; здесь просто включается режим показа.
    feo_per_item = len(categories_used) > 1

    if title:
        wish_title = title
    else:
        wish_title = f"Закупка по плану: {subsidy.name}, {date.today().strftime('%d.%m.%Y')}"

    wish_body = WishCreate(
        title=wish_title,
        subsidy_id=subsidy_id,
        feo_category_id=feo_category_id,
        feo_per_item=feo_per_item,
        # Владелец (26.09, закупка PEE-2026-00957): «с чего ты поставил 22%?»
        # — план закупок не хранит ставки НДС вообще (FeoPlannedItem не имеет
        # поля НДС), поэтому заявка «из плана» НЕ должна выглядеть так, будто
        # у неё есть единая известная ставка. Раньше vat_mode здесь не
        # задавался вовсе — create_wish() подставлял дефолт 'uniform' (см. её
        # `body.vat_mode or 'uniform'), и форма закупки после конвертации
        # показывала переключатель «Одинаковый на всю закупку» с полем ставки
        # — а PurchaseVatBlock.vue поверх пустой ставки (vat_rate=None)
        # подставлял ФОЛЬКЛОРНЫЙ фолбэк 22% (см. фикс там же). vat_mode=
        # 'per_item' переключает форму в режим «ставка — в каждой позиции»,
        # где ничего не выдумывается; vat_applicable=None ("ещё не знаю") —
        # осознанный дефолт по той же причине. Позиции (item_dicts выше)
        # vat_rate вообще не передают — WishItem.vat_rate остаётся None
        # (см. app/routers/wishes.py::item_data.get('vat_rate')).
        vat_mode="per_item",
        vat_applicable=None,
        items=item_dicts,
    )
    wish_out = await create_wish(body=wish_body, db=db, current_user=current_user)

    return {
        "wish_id": wish_out.id,
        "title": wish_out.title,
        "items_count": len(item_dicts),
        "warnings": warnings,
    }
