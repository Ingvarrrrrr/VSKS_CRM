from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, delete, func
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.auth.jwt import (
    get_current_user, get_org_filter,
    OWNER_ROLES,
)
from app.models.user import User
from app.models.wish import Wish
from app.models.wish_item import WishItem
from app.models.wish_member import WishMember
from app.schemas.wishes import WishCreate, WishUpdate, WishOut
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.contract import Contract
from app.models.feo_planned_item import FeoPlannedItem
from app.services.item_contractor import set_item_contractor
from app.services.item_amounts import line_total, apply_item_amounts, effective_vat_on_top, effective_vat_rate
from app.services.feo_item_lock import assert_item_price_not_locked
from app.services.item_forms import item_form_for_wish_item
# Владелец (22.10.2026, заявка №209): move_or_detach_planned_item/
# deactivate_if_orphaned больше не вызываются из update_wish — смена категории
# позиции по плану теперь всегда идёт через единственный гейт
# assert_wish_item_category_from_plan (422), см. app/services/
# wish_item_category_guard.py. Остальные хелперы автозаведения плана
# (_auto_assign_planned_items/_backfill_item_type_from_plan) переехали в
# app/services/wish_distribution.py вместе с _distribute_wish_to_purchases/
# _sync_purchase_from_wish, которые их используют (Правило №5, сессия 2026-09-06).
from app.services.wish_item_category_guard import (
    assert_wish_item_category_from_plan,
    detach_mismatched_planned_item,
)
from decimal import Decimal
# Перенос заявки в План закупок и обратно (Правило №5, сессия 2026-09-06,
# разрезание wishes.py по образцу purchases.py → purchase_ops.py) — вынесены в
# app/services/wish_distribution.py. Импорт здесь ОБЯЗАТЕЛЕН для re-export:
# app/routers/wish_approvals.py и app/services/wish_advance_conversion.py делают
# `from app.routers.wishes import _withdraw_wish_from_plan/_reset_approvals/
# _distribute_wish_to_purchases` — эти имена обязаны остаться доступны как
# атрибуты этого модуля. _collect_excess_warnings/_sync_purchase_from_wish нужны
# по тому же принципу — app/routers/wish_convert.py вызывает их через
# `wishes_core.<имя>` (см. докстринг wish_transitions.py про monkeypatch), а не
# прямым импортом из wish_distribution, чтобы весь путь «правки ядра видны
# роутерам-переходам» шёл одним способом.
from app.services.wish_distribution import (
    _withdraw_wish_from_plan,
    _reset_approvals,
    _distribute_wish_to_purchases,
    _collect_excess_warnings,
    _sync_purchase_from_wish,
)
# Вторая резка wishes.py (Правило №5, сессия 2026-09-08, по образцу первой —
# commit 89187a0 — и users.py → commit ca7b02c): сериализация (_enrich/
# _attach_purchase_matches/_wish_purchase_summaries_map) → app/services/
# wish_serializers.py; проверки доступа/членства и гейты (_is_wish_member/
# _ensure_*/_wish_locked_descr/_notify_pending_approvers/_wish_linked_purchases/
# CONTRACTED_STATUSES/_item_field/_is_meaningful_item/_as_date/_eff_date) →
# app/services/wish_access.py. Импорт здесь ОБЯЗАТЕЛЕН для re-export — те же
# причины и тот же приём, что у wish_distribution выше: потребители
# (wish_transitions.py/wish_convert.py/wish_export.py/wish_advance_conversion.py/
# wish_distribution.py/wish_lists.py/wish_items.py) зовут эти имена через
# `wishes_core.<имя>` или ленивым `from app.routers.wishes import <имя>`, а не
# напрямую из новых модулей.
from app.services.wish_serializers import (
    _enrich,
    _attach_purchase_matches,
    _attach_item_product_snapshot,
    _wish_purchase_summaries_map,
)
from app.services.wish_access import (
    CONTRACTED_STATUSES,
    _wish_linked_purchases,
    _is_wish_member,
    _ensure_no_pending_approvals,
    _as_date,
    _eff_date,
    _ensure_needed_dates,
    _ensure_feo_categories_assigned,
    _ensure_planned_items_assigned,
    _item_field,
    _is_meaningful_item,
    _wish_locked_descr,
    _notify_pending_approvers,
    ensure_wish_read_access,
)


def _is_saas(user: User) -> bool:
    """SaaS-роли (superadmin/account_owner) — обходят любые status-guard'ы."""
    return user.role in OWNER_ROLES


router = APIRouter(prefix="/api/wishes", tags=["wishes"])
# Предпросмотр дублей строк ТЗ заявки (21.09, corrections-21-09.md W3) —
# под-роутер БЕЗ своего prefix (Правило №5, образец: dashboard_charts.py →
# dashboard_type_drill.router). routes.py не трогается.
from app.routers.wish_tz import router as wish_tz_router
router.include_router(wish_tz_router)

# Phase 31: fields tracked for diff-highlighting (D-05..D-09)
# estimated_price is the wish amount proxy (Wish has no total_price column)
WISH_TRACKED_FIELDS: set[str] = {
    "title", "description", "status", "subsidy_id", "estimated_price",
}


async def _load_wish(wish_id: int, db: AsyncSession) -> Wish:
    """Load wish with all relationships."""
    result = await db.execute(
        select(Wish)
        .options(
            selectinload(Wish.creator),
            selectinload(Wish.approver),
            selectinload(Wish.assignee),
            selectinload(Wish.subsidy),
            selectinload(Wish.event),
            selectinload(Wish.executor),
            selectinload(Wish.items).selectinload(WishItem.planned_item),
            selectinload(Wish.stopped_by_user),
            selectinload(Wish.contractor),
            selectinload(Wish.rejected_by_user),
            selectinload(Wish.tz_waived_by_user),
            # Договор заявки (владелец, 12.10.2026) — вложенный contractor
            # договора нужен карточке (_enrich: contract_contractor_name),
            # лениво его трогать в async-коде нельзя.
            selectinload(Wish.contract).selectinload(Contract.contractor),
        )
        .where(Wish.id == wish_id)
    )
    wish = result.scalar_one_or_none()
    if wish is None:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    return wish


@router.get("/{wish_id}", response_model=WishOut)
async def get_wish(
    wish_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get single wish with items. Creator, assignee, or manager/admin of same org."""
    wish = await _load_wish(wish_id, db)
    # Правило №6: та же проверка, что и GET /api/wishes/{id}/tz-rows
    # (routers/wish_tz.py) — единственный источник «прав как у чтения заявки».
    await ensure_wish_read_access(wish, current_user, db)

    enriched = _enrich(wish)
    # Владелец (06.10.2026, заявка №115): предупреждение «ТЗ дороже плановой
    # позиции» видно сразу на карточке, не только после согласования/конвертации.
    from app.services.wish_tz_warnings import wish_tz_over_plan_warnings
    enriched.tz_over_plan_warnings = await wish_tz_over_plan_warnings(db, wish)
    mnames = (await db.execute(
        select(User.full_name, User.username)
        .join(WishMember, WishMember.user_id == User.id)
        .where(WishMember.wish_id == wish_id)
    )).all()
    enriched.member_names = [fn or un for fn, un in mnames]

    from app.models.wish_approval import WishApproval
    anames = (await db.execute(
        select(User.full_name, User.username)
        .join(WishApproval, WishApproval.user_id == User.id)
        .where(WishApproval.wish_id == wish_id)
        .order_by(WishApproval.order_num)
    )).all()
    enriched.approver_names = [fn or un for fn, un in anames]
    enriched.purchase_ids = (await db.execute(
        select(Purchase.id).where(Purchase.wish_id == wish_id).order_by(Purchase.id)
    )).scalars().all()
    # Пункт 4 (владелец, 2026-08-13): номер/статус/сумма для меню «Перейти в закупку».
    enriched.purchases = (await _wish_purchase_summaries_map([wish_id], db)).get(wish_id, [])
    # items уже загружены selectinload'ом в _load_wish — суммируем в памяти,
    # без доп. запроса (см. items_total в list_wishes для батч-версии).
    enriched.items_total = sum((it.total_price or Decimal("0")) for it in (wish.items or [])) or Decimal("0")

    # W1: contracted_locked — есть ли закупка в статусе Договор+
    # Правка владельца (2026-08-18): сообщение о блокировке должно называть
    # конкретную закупку и её реальную стадию, а не всегда «Договор» — см.
    # _wish_locked_descr. contracted_locked_reason — готовая строка для баннера
    # на фронте (frontend/src/views/WishesView.vue), None если не заблокировано.
    _locked_descr = await _wish_locked_descr(wish_id, db)
    enriched.contracted_locked = bool(_locked_descr)
    enriched.contracted_locked_reason = _locked_descr

    # W-diff: «двойник» каждой позиции в закупке — только карточка, не список
    await _attach_purchase_matches(wish, enriched, db)
    # Задача 2 (владелец, 2026-09-20): фото/актуальность цены товара каталога у
    # каждой позиции — только карточка, не список (см. докстринг функции).
    await _attach_item_product_snapshot(wish, enriched, db)

    # Phase 31: unseen_fields for single wish GET (D-05..D-09)
    try:
        from app.routers.entity_changes import get_unseen_map as _get_unseen_map
        _unseen_single = await _get_unseen_map(db, 'wish', [wish_id], current_user.id)
        _unseen_fields = _unseen_single.get(wish_id, [])
        enriched.unseen_fields = _unseen_fields
        enriched.unseen_changes_count = len(_unseen_fields)
    except Exception as _exc:
        import logging as _log
        _log.getLogger(__name__).warning("unseen wish single failed: %s", _exc)

    return enriched


@router.post("/{wish_id}/copy", response_model=WishOut, status_code=201)
async def copy_wish(
    wish_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Копирование заявки (владелец, 2026-08-13): «при переделывании больших
    заявок не приходилось делать двойную работу — могут быть однотипные заявки
    с небольшим расхождением». Создаёт НОВУЮ заявку-черновик.

    Копируется ТОЛЬКО то, что описывает сам товар — item_name/item_type/
    product_id/quantity/unit/country_origin по каждой позиции — и заголовок
    исходной заявки с пометкой «(копия)».

    НЕ копируется (владелец прямо просил дозаполнять и проверять, «куда что
    идёт»): категории ФЭО у позиций (feo_category_id), привязка к плановым
    позициям (feo_planned_item_id/match_confirmed), НДС-ставка и over_plan,
    цены (unit_price/total_price), даты потребности (needed_date), исполнитель,
    согласующие, статус, привязки к закупкам, вложения. Сама новая заявка
    всегда создаётся в статусе 'draft' (как в create_wish), автор — текущий
    пользователь.

    subsidy_id копируется «как есть» — это рамка (бюджет), в которой человек
    работает, а не «куда что идёт» внутри неё. org_id берётся из субсидии
    (если она задана — ПРАВИЛО №6, тот же источник, что и create_wish/
    update_wish, app/services/wish_org.py), иначе — org_id исходной заявки;
    видимость субсидии здесь ПОВТОРНО не проверяется — исходная заявка уже
    прошла проверку доступа чуть выше (ensure_wish_read_access внутри
    видимости копирования), а субсидия, на неё ссылающаяся, видна тому, кто
    видит заявку.

    Права: та же проверка видимости, что в GET /{wish_id} (без доп. ролевых
    ограничений сверх неё — копировать может любой, кто видит заявку).
    """
    wish = await _load_wish(wish_id, db)
    org_ids = get_org_filter(current_user)
    if org_ids is not None and wish.org_id not in org_ids:
        raise HTTPException(status_code=403, detail="Нет доступа к этой заявке")
    if current_user.role == 'employee' and wish.created_by != current_user.id and wish.assigned_to != current_user.id:
        member_res = await db.execute(
            select(WishMember).where(
                WishMember.wish_id == wish_id,
                WishMember.user_id == current_user.id,
            )
        )
        if member_res.scalar_one_or_none() is None:
            from app.models.wish_approval import WishApproval
            appr = await db.execute(
                select(WishApproval.id).where(
                    WishApproval.wish_id == wish_id,
                    WishApproval.user_id == current_user.id,
                ).limit(1)
            )
            if appr.scalar_one_or_none() is None:
                raise HTTPException(status_code=403, detail="Нет доступа к этой заявке")

    from app.schemas.wishes import _clamp_title
    new_title = _clamp_title(f"{wish.title} (копия)")

    from app.services.wish_org import wish_org_id_for_subsidy_or_fallback
    new_org_id = await wish_org_id_for_subsidy_or_fallback(db, wish.subsidy_id, wish.org_id)

    new_wish = Wish(
        org_id=new_org_id,
        title=new_title,
        subsidy_id=wish.subsidy_id,
        status="draft",
        created_by=current_user.id,
    )
    db.add(new_wish)
    await db.flush()

    for it in (wish.items or []):
        db.add(WishItem(
            wish_id=new_wish.id,
            product_id=it.product_id,
            item_name=it.item_name,
            item_type=it.item_type,
            quantity=it.quantity,
            unit=it.unit,
            country_origin=it.country_origin,
            tz_description=getattr(it, 'tz_description', None),
        ))

    await db.commit()
    new_wish = await _load_wish(new_wish.id, db)
    enriched = _enrich(new_wish)
    enriched.items_total = sum((it.total_price or Decimal("0")) for it in (new_wish.items or [])) or Decimal("0")
    return enriched


@router.post("/", response_model=WishOut, status_code=201)
async def create_wish(
    body: WishCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new wish (all roles)."""
    from app.services.subsidy_draft_guard import assert_subsidy_approved_for_binding
    await assert_subsidy_approved_for_binding(db, body.subsidy_id)

    # Прод-баг (заявка №209, 22.10.2026): org_id заявки с субсидией = org_id
    # субсидии, не произвольный элемент get_org_filter (ПРАВИЛО №6, единственный
    # источник — app/services/wish_org.py::resolve_wish_org_id).
    from app.services.wish_org import resolve_wish_org_id
    org_id = await resolve_wish_org_id(db, current_user, body.subsidy_id)

    # Правило владельца (22.10.2026): «На чьё имя заявка» — только штат
    # организации субсидии ЗАЯВКИ. Та же формула, что у служебки закупки
    # (ПРАВИЛО №6) — app/services/service_note_people.py::assert_wish_assigned_to_in_staff.
    if body.assigned_to is not None:
        from app.services.service_note_people import assert_wish_assigned_to_in_staff
        await assert_wish_assigned_to_in_staff(db, body.subsidy_id, body.assigned_to)

    # Владелец (22.10.2026, заявка №209): только рамочный договор субсидии
    # заявки/другой субсидии ТОЙ ЖЕ организации (ПРАВИЛО №6, единственная
    # проверка — app/services/contract_subsidy_scope.py::ensure_wish_contract_allowed).
    if body.contract_id is not None:
        from app.services.contract_subsidy_scope import ensure_wish_contract_allowed
        await ensure_wish_contract_allowed(db, body.contract_id, body.subsidy_id)

    wish = Wish(
        org_id=org_id,
        title=body.title,
        category=body.category,
        description=body.description,
        quantity=body.quantity,
        unit=body.unit,
        estimated_price=body.estimated_price,
        link=body.link,
        priority=body.priority,
        desired_date=body.desired_date,
        justification=body.justification,
        subsidy_id=body.subsidy_id,
        feo_category_id=body.feo_category_id,
        event_id=body.event_id,
        assigned_to=body.assigned_to,
        executor_id=body.executor_id,
        execution_deadline=body.execution_deadline,
        status="draft",
        created_by=current_user.id,
        feo_per_item=body.feo_per_item,
        vat_mode=body.vat_mode or 'uniform',
        vat_applicable=body.vat_applicable,
        vat_rate=body.vat_rate,
        vat_exemption_article=body.vat_exemption_article,
        tz_vat_on_top=body.tz_vat_on_top,
        # item-forms-accommodation-transport.md: заявка получает собственный
        # contract_form (владелец, 2026-09-15) — источник item_form_for_wish
        # ниже, тот же принцип, что и у Purchase.contract_form.
        contract_form=body.contract_form,
        # Договор заявки — необязательный (владелец, 12.10.2026). См. Wish.contract_id.
        contract_id=body.contract_id,
    )
    db.add(wish)
    await db.flush()

    # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
    if body.contractor_id is not None:
        from app.models.contractor import Contractor as _Contractor
        _create_contractor = await db.get(_Contractor, body.contractor_id)
        if _create_contractor:
            set_item_contractor(wish, contractor=_create_contractor, name=body.contractor_name)
        else:
            set_item_contractor(wish, contractor_id=body.contractor_id)
    elif body.contractor_name:
        set_item_contractor(wish, name=body.contractor_name)

    if body.items:
        # item-forms-accommodation-transport.md: форма позиций заявки выводится
        # из wish.contract_form — по КАЖДОЙ позиции (item_form_for_wish_item),
        # «Проживание и питание» допускает разные формы строк одной заявки
        # (mirrors purchases.py create_purchase).
        for item_data in body.items:
            if not _is_meaningful_item(item_data):
                continue  # пустая строка-заготовка — в БД не пишем
            # Правило владельца (22.10.2026, заявка №209), ПРАВИЛО №6 —
            # эффективная категория позиции (per_item/шапка, тот же
            # резолвер, что и у остальных проверок — app/services/
            # feo_effective_category.py) не может быть ФОТ для товара/
            # услуги/работы. До записи позиции.
            from app.services.feo_effective_category import effective_item_feo_category_id
            from app.services.payroll_category_guard import assert_no_goods_in_payroll, default_wish_item_type
            _eff_cat_id = effective_item_feo_category_id(
                bool(body.feo_per_item), body.feo_category_id, item_data.get('feo_category_id'),
            )
            _item_type_for_create = default_wish_item_type(item_data)
            await assert_no_goods_in_payroll(db, _eff_cat_id, [{
                "item_name": item_data.get('item_name', ''),
                "item_type": _item_type_for_create,
            }])
            from app.services.units_okei import normalize_unit as _norm_okei_unit
            _raw_unit = item_data.get('unit')
            _unit_clean = _norm_okei_unit(_raw_unit) or _raw_unit or 'Штука'
            wi = WishItem(
                wish_id=wish.id,
                product_id=item_data.get('product_id'),
                item_name=item_data.get('item_name', ''),
                item_type=_item_type_for_create,
                quantity=item_data.get('quantity', 1),
                unit=_unit_clean,
                unit_price=item_data.get('unit_price', 0),
                total_price=item_data.get('total_price', 0),
                extra_attrs=item_data.get('extra_attrs') or {},  # item-forms-accommodation-transport.md
                item_form=item_data.get('item_form'),  # «Проживание и питание»
                country_origin=item_data.get('country_origin', 'РФ'),
                feo_category_id=item_data.get('feo_category_id'),  # B9
                feo_planned_item_id=item_data.get('feo_planned_item_id'),  # привязка к плановой позиции плана закупок
                over_plan=item_data.get('over_plan', False),
                needed_date=_as_date(item_data.get('needed_date')),  # W2
                vat_rate=item_data.get('vat_rate'),
                vat_on_top=item_data.get('vat_on_top'),
                # Своё ТЗ позиции (владелец, 14.10.2026, план item-tz-description.md) —
                # см. app/services/item_tz.py.
                tz_description=item_data.get('tz_description'),
                # Владелец (14.10.2026): позиция ЗАГРУЖЕНА из Плана закупок —
                # ставится ТОЛЬКО app.services.plan_to_wish.build_items_from_plan
                # (ПРАВИЛО №6); ручное создание заявки его не присылает (dict.get
                # по умолчанию False). См. app/services/feo_item_lock.py.
                from_plan=item_data.get('from_plan', False),
            )
            _is_adv_create = getattr(wish, "source", None) == "advance_report"
            await assert_wish_item_category_from_plan(
                db, wi, _eff_cat_id, is_advance_report=_is_adv_create,
            )
            await detach_mismatched_planned_item(
                db, wi, _eff_cat_id, is_advance_report=_is_adv_create, preserve_auto_created=False,
            )
            _row_item_form_wish_create = item_form_for_wish_item(wish, wi)
            if _row_item_form_wish_create:
                apply_item_amounts(wi, _row_item_form_wish_create)
            db.add(wi)
        await db.flush()

    await db.commit()
    wish = await _load_wish(wish.id, db)
    return _enrich(wish)


@router.put("/{wish_id}", response_model=WishOut)
async def update_wish(
    wish_id: int,
    body: WishUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a wish.
    Draft/rejected: full edit.
    Submitted/approved/converted: edit allowed (for all non-SaaS if not contracted-locked),
    then resets approval chain and re-notifies approvers.
    B3: contracted-locked wishes (purchase in Договор+) are read-only.
    """
    wish = await _load_wish(wish_id, db)
    # ИСПРАВЛЕНИЕ К1 (QA-итерация 2, 19.10.2026): _is_saas(account_owner)
    # обходил ВСЕ проверки ниже без привязки к аккаунту — см. delete_wish.
    from app.services.wish_access import ensure_wish_read_access
    await ensure_wish_read_access(wish, current_user, db)

    if not _is_saas(current_user) and wish.created_by != current_user.id:
        # Участники заявки (WishMember), менеджеры, адресат, согласующие из цепочки
        # или пользователи с правом wish.edit_feo тоже могут сохранять изменения
        # (в т.ч. корректировать категорию ФЭО после отката заявки в черновик).
        if not await _is_wish_member(wish_id, current_user.id, db):
            from app.auth.jwt import MANAGER_ROLES
            from app.auth.permissions import has_org_key
            from app.models.wish_approval import WishApproval
            is_chain_approver = (await db.execute(
                select(WishApproval.id).where(
                    WishApproval.wish_id == wish_id,
                    WishApproval.user_id == current_user.id,
                ).limit(1)
            )).scalar_one_or_none() is not None
            can_edit_feo = await has_org_key(
                current_user, db, wish.org_id, "wish.edit_feo", subsidy_id=wish.subsidy_id
            )
            if not (
                current_user.role in MANAGER_ROLES
                or wish.assigned_to == current_user.id
                or is_chain_approver
                or can_edit_feo
            ):
                raise HTTPException(
                    status_code=403,
                    detail="Редактировать заявку может автор, участник или согласующий заявки",
                )

    # W2: contracted-lock replaces old draft-only gate
    if not _is_saas(current_user):
        _locked_descr = await _wish_locked_descr(wish.id, db)
        if _locked_descr:
            # Владелец (30.09, заявка №68): компаньон авансового отчёта
            # (source='advance_report') согласовывает ВОЗМЕЩЕНИЕ сотруднику —
            # это согласование нужно независимо от того, до какой стадии
            # (договор/оплата) дошла сама закупка расходов. Блокировка
            # «привязана к закупке на стадии договора» остаётся только для
            # правки СОСТАВА/цен заявки (body.items) — расхождение позиций с
            # уже задокументированной закупкой действительно опасно; правка
            # прочих полей (комментарий, согласующие и т.п.) — нет.
            _advance_locked_exempt = (
                getattr(wish, 'source', None) == 'advance_report' and body.items is None
            )
            if not _advance_locked_exempt:
                raise HTTPException(
                    status_code=409,
                    detail=f"Заявка привязана к закупке — {_locked_descr}. Редактирование запрещено",
                )
        # SaaS is always allowed; for others allow draft/rejected AND submitted/approved/converted

    # Владелец (2026-08-13): «После согласования заявку править нельзя, только в
    # закупке» — на статусе 'converted' заявка уже в Плане закупок, единственный
    # источник правды для позиций — сама закупка (PurchaseItem), а не WishItem.
    # Раньше правка позиций тут ЧАСТИЧНО синхронизировалась в закупку
    # (_sync_wish_items_to_purchases копировал название/кол-во/цену, но НЕ
    # категорию ФЭО) — данные расходились: в заявке позиция в одной категории,
    # в закупке в другой. Теперь правка позиций конвертированной заявки
    # отклоняется явно; несущественные поля заявки (приоритет, срок и т.п.)
    # по-прежнему редактируемы — блокируются только `items`.
    if not _is_saas(current_user) and wish.status == "converted" and body.items is not None:
        # Баг с прода (заявка №85, покупка №960, 2026-09-29): текст называл
        # «закупку №636» — на самом деле не та закупка. Две причины были
        # сложены в одной строке:
        #  1) `p.purchase_number or p.id` — purchase_number почти всегда NULL
        #     (легаси-поле), поэтому текст ВСЕГДА показывал голый p.id вместо
        #     настоящего реестрового номера (РЕЕ-2026-00960) — сейчас берём
        #     registry_number, единственный актуальный номер закупки.
        #  2) `_wish_linked_purchases` не фильтрует по статусу — отменённая
        #     («cancelled») закупка от более раннего переоформления заявки
        #     (см. app/services/wish_advance_conversion.py) могла остаться
        #     привязанной к той же заявке и попасть в список первой. Реальная,
        #     действующая закупка заявки — единственная НЕ cancelled.
        _linked_purchases = [
            p for p in (await _wish_linked_purchases(wish_id, db)) if p.status != "cancelled"
        ]
        _purchase_nums = ", ".join(
            f"№{p.registry_number or p.purchase_number or p.id}" for p in _linked_purchases
        ) or "не найдена"
        _detail = (
            "Заявка уже в плане закупок — изменения вносятся в закупке "
            f"({_purchase_nums})"
        )
        if getattr(wish, 'source', None) == 'advance_report':
            _detail = (
                "Заявка уже согласована как возмещение по авансовому отчёту — состав "
                f"правится в самой закупке-авансовом отчёте ({_purchase_nums}), не в заявке."
            )
        raise HTTPException(status_code=409, detail=_detail)

    # Capture old status BEFORE mutation
    old_status = wish.status

    # Phase 31: capture old values for diff-tracking BEFORE any mutation (D-05..D-09)
    _old_wish_values = {f: getattr(wish, f, None) for f in WISH_TRACKED_FIELDS}

    # A1 fix: снимок существенных скалярных полей ДО мутации (Дыра 2)
    # Жалоба владельца 2026-08-13: привязка позиции к категории/плановой позиции
    # ФЭО — это маршрутизация по бюджету, а не смена предмета закупки. Согласующий
    # привязывал позицию к ФЭО и нажимал «Сохранить» уже ПОСЛЕ того, как согласовал —
    # feo_category_id в этом наборе стирал его же согласование («повторное
    # согласование» без реального изменения того, ЧТО закупается). За перерасход
    # отвечают отдельные гейты (assert_no_unapproved_excess / потолок субсидии),
    # поэтому feo_category_id сюда не входит.
    _APPROVAL_SENSITIVE_FIELDS: set[str] = {
        "title", "subsidy_id", "estimated_price",
        "quantity", "unit", "justification",
    }
    _old_sensitive = {f: getattr(wish, f, None) for f in _APPROVAL_SENSITIVE_FIELDS}

    # A1 fix: снимок позиций ДО мутации для точного сравнения (Дыра 1)
    # feo_category_id намеренно НЕ входит в кортеж сравнения — см. комментарий
    # у _APPROVAL_SENSITIVE_FIELDS выше (жалоба 2026-08-13).
    _old_items = {
        wi.id: (
            str(wi.item_name or ''),
            str(wi.unit or ''),
            float(wi.quantity or 0),
            float(wi.unit_price or 0),
            float(wi.total_price or 0),
        )
        for wi in (wish.items or [])
    }

    # Снимок ДО мутации — нужен ensure_wish_contract_allowed ниже, чтобы
    # проверять только РЕАЛЬНУЮ смену договора (заявка №209, 22.10.2026).
    _old_contract_id = wish.contract_id
    _old_wi_feo_snapshot = {
        wi.id: (wi.feo_category_id, wi.feo_planned_item_id)
        for wi in (wish.items or []) if wi.id is not None
    }

    if body.subsidy_id is not None:
        from app.services.subsidy_draft_guard import assert_subsidy_approved_for_binding
        await assert_subsidy_approved_for_binding(db, body.subsidy_id)
        # Доработка после ревью (22.10.2026): фронт (buildWishPayload) шлёт
        # subsidy_id в КАЖДОМ PUT, даже когда субсидия не менялась — пересчёт
        # org_id (и, значит, ensure_subsidy_visible) только когда субсидия
        # РЕАЛЬНО меняется, иначе согласующий, видящий заявку, но не карточку
        # субсидии, получал бы 404 на обычное сохранение без единой правки
        # субсидии (регрессия прошлого фикса заявки №209). Снимок wish.subsidy_id
        # здесь — ЕЩЁ старое значение (setattr-цикл update_data ниже его не
        # трогал, body.subsidy_id применяется тем же циклом позже).
        if body.subsidy_id != wish.subsidy_id:
            # Прод-баг (заявка №209, 22.10.2026) — тот же хелпер, что create_wish:
            # смена субсидии правкой заявки переносит её в организацию субсидии
            # (ПРАВИЛО №6, app/services/wish_org.py::resolve_wish_org_id).
            # ensure_subsidy_visible внутри — subsidy_id пришёл из тела запроса
            # этого PUT, видимость обязана быть проверена (ПРАВИЛО №8 п.2).
            from app.services.wish_org import resolve_wish_org_id
            wish.org_id = await resolve_wish_org_id(db, current_user, body.subsidy_id)

    # Правило владельца (22.10.2026): «На чьё имя заявка» — только штат
    # организации субсидии ЗАЯВКИ (ПРАВИЛО №6, та же формула, что у служебки
    # закупки — app/services/service_note_people.py::assert_wish_assigned_to_in_staff).
    # Проверяем ТОЛЬКО при реальной смене значения (старые заявки не ломаем —
    # фронт шлёт это поле в каждом PUT). Если субсидия и assigned_to меняются
    # одновременно — проверяем по НОВОЙ субсидии: body.subsidy_id уже пришёл,
    # wish.subsidy_id ещё старое (setattr-цикл ниже его применит позже).
    if body.assigned_to is not None and body.assigned_to != wish.assigned_to:
        from app.services.service_note_people import assert_wish_assigned_to_in_staff
        _new_subsidy_id_for_assignee = body.subsidy_id if body.subsidy_id is not None else wish.subsidy_id
        await assert_wish_assigned_to_in_staff(db, _new_subsidy_id_for_assignee, body.assigned_to)

    # Прод-баг (заявка №206/закупка РЕЕ-2026-04252, 20.10.2026) — тот же
    # дефект, что в wish_transitions.py::patch_wish_execution (см. комментарий
    # там): смена категории ФЭО шапки должна сразу тащить за собой позиции,
    # когда feo_per_item=False. Снимок ДО setattr-цикла ниже (он же переставит
    # wish.feo_category_id).
    _old_header_cat_id_for_sync = wish.feo_category_id

    update_data = body.model_dump(exclude_none=True, exclude={'items'})
    for field, value in update_data.items():
        setattr(wish, field, value)

    # Контрагент — необязательное поле (владелец, 2026-08-17), а «необязательное»
    # значит, что его можно и СНЯТЬ, не только поставить. Общий model_dump(exclude_none=True)
    # выше НЕ трогаем скопом: на нём годами держится поведение остальных Optional-полей
    # формы заявки («ключ отсутствует/null» = «не менять», привычно для частичных PUT —
    # например автосохранение одного поля не должно стирать все остальные) — массовая
    # замена на exclude_unset рисковала бы молча обнулить что-то, что никто не просил
    # чистить. Поэтому точечно, только для contractor_id/contractor_name: используем
    # body.model_fields_set — Pydantic v2 кладёт туда имя поля, если СООТВЕТСТВУЮЩИЙ КЛЮЧ
    # реально присутствовал в JSON тела запроса (даже если значение — null), и не кладёт,
    # если ключ отсутствовал вовсе. Так «прислали null» (пользователь снял контрагента)
    # отличается от «ключ не прислали» (например, автосохранение другого поля заявки —
    # значение контрагента трогать не должно).
    # ПРАВИЛО №6 (группа D5): единственный писатель контрагента — item_contractor.
    # set_item_contractor (FK — источник истины, текст обнуляется, когда FK задан).
    # Partial-update нюанс (см. комментарий выше про model_fields_set): поле,
    # которое НЕ пришло ключом в этом запросе, не трогаем — только contractor_id
    # принудительно обнуляет текст ВСЕГДА, когда сам он устанавливается ненулевым
    # (инвариант «текст только при contractor_id IS NULL» не может ждать, пока
    # придёт ещё и contractor_name отдельным запросом).
    if 'contractor_id' in body.model_fields_set:
        if body.contractor_id is not None:
            from app.models.contractor import Contractor as _Contractor
            _new_contractor = await db.get(_Contractor, body.contractor_id)
            if _new_contractor:
                set_item_contractor(
                    wish, contractor=_new_contractor,
                    name=(body.contractor_name if 'contractor_name' in body.model_fields_set else None),
                )
            else:
                # Контрагент с таким id не найден — ставим голый FK, текст всё равно NULL.
                set_item_contractor(wish, contractor_id=body.contractor_id)
        else:
            # Снятие контрагента: FK → NULL; contractor_name трогаем ТОЛЬКО если он
            # реально пришёл в этом же запросе, иначе не вносим шум в чужое поле.
            wish.contractor_id = None
            if 'contractor_name' in body.model_fields_set:
                wish.contractor_name = body.contractor_name
    elif 'contractor_name' in body.model_fields_set:
        if wish.contractor_id:
            import logging as _logging
            _logging.getLogger(__name__).warning(
                "update_wish: contractor_name=%r проигнорирован — у заявки id=%s уже задан "
                "contractor_id=%s (FK остаётся источником истины)",
                body.contractor_name, wish.id, wish.contractor_id,
            )
        else:
            wish.contractor_name = body.contractor_name

    # НДС «ещё не знаю» (владелец, 2026-09-17, PurchaseVatBlock.vue::UNKNOWN) —
    # тот же нюанс частичного обновления, что и у contractor_id выше: общий
    # exclude_none-дамп молча ВЫКИДЫВАЕТ vat_applicable=None из update_data,
    # так что явный выбор «ещё не знаю» не отличить от «поле не прислали» и
    # заявка тихо остаётся с прежним значением — ровно то, на что жаловался
    # владелец («ничего не могу ввести»). model_fields_set отличает «пришёл
    # null» от «ключа не было» для ЛЮБОГО значения, не только null — держим
    # ветку одной, не заводим отдельную только под null.
    if 'vat_applicable' in body.model_fields_set:
        wish.vat_applicable = body.vat_applicable
    if 'vat_rate' in body.model_fields_set:
        wish.vat_rate = body.vat_rate
    if 'vat_exemption_article' in body.model_fields_set:
        wish.vat_exemption_article = body.vat_exemption_article
    if 'executor_id' in body.model_fields_set:
        wish.executor_id = body.executor_id
    if 'execution_deadline' in body.model_fields_set:
        wish.execution_deadline = body.execution_deadline

    # Договор заявки — необязательное поле (владелец, 12.10.2026), тот же
    # нюанс частичного обновления, что у contractor_id/vat_applicable выше:
    # общий exclude_none-дамп молча выкидывает contract_id=None, когда человек
    # явно снимает выбранный договор — model_fields_set отличает «пришёл
    # null» от «ключа не было».
    if 'contract_id' in body.model_fields_set:
        wish.contract_id = body.contract_id
        # Владелец (22.10.2026, заявка №209): только рамочный договор субсидии
        # заявки/другой субсидии ТОЙ ЖЕ организации (ПРАВИЛО №6, единственная
        # проверка — app/services/contract_subsidy_scope.py::ensure_wish_contract_allowed).
        # Против ИТОГОВОЙ субсидии: setattr-цикл выше уже применил body.subsidy_id
        # к wish.subsidy_id. Только при реальной смене договора.
        if body.contract_id != _old_contract_id:
            from app.services.contract_subsidy_scope import ensure_wish_contract_allowed
            await ensure_wish_contract_allowed(db, body.contract_id, wish.subsidy_id)

    # Владелец (01.10, прод: закупка РЕЕ-2026-00975/заявка №98, инцидент см.
    # ПРАВИЛО №6): шапка (subsidy_id/feo_category_id/event_id) заявки-компаньона
    # авансового отчёта зеркалится в связанную закупку и здесь — ПОЛНОЕ сохранение
    # заявки (PUT, автор/участник правит форму), не только PATCH /execution
    # согласующего (wish_transitions.py::patch_wish_execution, строки 417-428).
    # Автор поставила subsidy_id=7 в карточке заявки и сохранила PUT — закупка
    # осталась с subsidy_id=NULL, пропала из реестров (фильтры по субсидии).
    # Переиспользуем apply_wish_header_to_purchase (advance_wish_sync.py:112) —
    # тот же источник истины, что и в PATCH-ветке, не вторая копия формулы.
    # model_fields_set (а не "is not None"): мирроим только то, что реально
    # пришло ключом в payload — чтобы частичный PUT не затёр поле закупки тем,
    # чего в запросе не было вовсе. Явный null (снятие субсидии) мирроим тоже —
    # buildWishPayload на фронте всегда шлёт subsidy_id ключом (спред
    # `...wishForm.value`), так что для формы заявки это не риск.
    _is_advance_wish_put = getattr(wish, "source", None) == "advance_report"
    if _is_advance_wish_put and (
        body.model_fields_set & {"subsidy_id", "feo_category_id", "feo_per_item", "event_id"}
    ):
        from app.services.advance_wish_sync import apply_wish_header_to_purchase
        _companion_purchase_put = (await db.execute(
            select(Purchase).where(
                Purchase.wish_id == wish.id, Purchase.purchase_method == "advance",
            ).limit(1)
        )).scalar_one_or_none()
        if _companion_purchase_put:
            apply_wish_header_to_purchase(_companion_purchase_put, wish)

    # Плановые позиции следуют за сменой категории (владелец, 2026-08-17):
    # предупреждения, когда привязку пришлось снять вместо переезда (см. ветку
    # non-draft ниже) — возвращаются в ответе, не проглатываются молча.
    _plan_transfer_warnings: list[str] = []

    if wish.feo_category_id != _old_header_cat_id_for_sync and wish.feo_category_id is not None:
        from app.services.wish_item_category_guard import MSG_HEADER_LOCKED, wish_items_all_plan_linked
        if wish_items_all_plan_linked(wish.items or [], is_advance_report=_is_advance_wish_put):
            raise HTTPException(status_code=422, detail=MSG_HEADER_LOCKED)
        if not bool(getattr(wish, "feo_per_item", False)):
            from app.services.payroll_category_guard import assert_no_goods_in_payroll
            await assert_no_goods_in_payroll(db, wish.feo_category_id, wish.items or [])
        from app.services.feo_effective_category import sync_items_to_header_category
        _plan_transfer_warnings.extend(await sync_items_to_header_category(
            wish.items or [], _old_header_cat_id_for_sync, wish.feo_category_id,
            bool(getattr(wish, "feo_per_item", False)), db,
            is_advance_report=_is_advance_wish_put,
        ))

    if body.items is not None:
        # Обновляем существующие позиции in-place по id (в т.ч. в статусе 'draft'
        # и 'rejected'), чтобы НЕ стирать WishItem.id, WishItem.target_column_key
        # и FK PurchaseItem.wish_item_id (ON DELETE SET NULL иначе разрушал уже
        # сделанную разбивку по закупкам при возврате заявки в черновик).
        # Для 'draft'/'rejected' также поддерживается:
        #   - фолбэк-сопоставление по нормализованному имени, если id не передан;
        #   - добавление новых позиций (без совпавшего существующего WishItem);
        #   - удаление позиций, выпавших из payload ИЛИ обнулённых (quantity <= 0).
        from app.services.payroll_category_guard import (
            default_wish_item_type,
            assert_no_goods_in_payroll,
        )
        existing_items = {wi.id: wi for wi in wish.items}
        explicit_ids = {
            (d.get('id') if isinstance(d, dict) else getattr(d, 'id', None))
            for d in body.items
        }
        unclaimed_by_name: dict[str, list[WishItem]] = {}
        if old_status in ("draft", "rejected"):
            for _ewi in wish.items:
                if _ewi.id not in explicit_ids:
                    _k = (_ewi.item_name or "").strip().lower()
                    unclaimed_by_name.setdefault(_k, []).append(_ewi)

        payload_ids: set[int] = set()
        new_items_to_add: list[WishItem] = []

        for item_data in body.items:
            # Если у позиции явно поставили quantity <= 0 (например, «было 10 БОП
            # стало 0»), принудительно обнуляем total_price в копии слота, чтобы
            # _is_meaningful_item вернул False и позиция ушла в ids_to_delete.
            if (
                isinstance(item_data, dict)
                and 'quantity' in item_data
                and item_data['quantity'] is not None
                and float(item_data['quantity'] or 0) <= 0
            ):
                item_data = {**item_data, 'total_price': 0}

            if not _is_meaningful_item(item_data):
                continue  # пустая строка-заготовка или обнулённая позиция — в БД не оставляем

            item_id = item_data.get('id') if isinstance(item_data, dict) else getattr(item_data, 'id', None)
            wi = existing_items.get(item_id) if item_id else None
            if wi is None and item_id is None and old_status in ("draft", "rejected"):
                _k = (item_data.get('item_name') or "").strip().lower()
                _bucket = unclaimed_by_name.get(_k)
                wi = _bucket.pop(0) if _bucket else None

            if wi is None:
                if old_status not in ("draft", "rejected"):
                    continue
                from app.services.units_okei import normalize_unit as _norm_okei_unit
                _raw_unit_new = item_data.get('unit')
                _unit_new = _norm_okei_unit(_raw_unit_new) or _raw_unit_new or 'Штука'
                wi = WishItem(
                    wish_id=wish.id,
                    product_id=item_data.get('product_id'),
                    item_name=item_data.get('item_name', ''),
                    item_type=default_wish_item_type(item_data),
                    quantity=item_data.get('quantity', 1),
                    unit=_unit_new,
                    unit_price=item_data.get('unit_price', 0),
                    total_price=item_data.get('total_price', 0),
                    extra_attrs=item_data.get('extra_attrs') or {},
                    item_form=item_data.get('item_form'),
                    country_origin=item_data.get('country_origin', 'РФ'),
                    feo_category_id=item_data.get('feo_category_id'),
                    feo_planned_item_id=item_data.get('feo_planned_item_id'),
                    over_plan=item_data.get('over_plan', False),
                    needed_date=_as_date(item_data.get('needed_date')),
                    vat_rate=item_data.get('vat_rate'),
                    vat_on_top=item_data.get('vat_on_top'),
                    tz_description=item_data.get('tz_description'),
                    from_plan=item_data.get('from_plan', False),
                    target_column_key=item_data.get('target_column_key'),
                )
                await assert_wish_item_category_from_plan(
                    db, wi, item_data.get('feo_category_id'), is_advance_report=_is_advance_wish_put,
                )
                _eff_new_wi_cat = (
                    wi.feo_category_id
                    if bool(getattr(wish, "feo_per_item", False))
                    else (wish.feo_category_id if wish.feo_category_id is not None else wi.feo_category_id)
                )
                await detach_mismatched_planned_item(
                    db, wi, _eff_new_wi_cat, is_advance_report=_is_advance_wish_put, preserve_auto_created=True,
                )
                await assert_no_goods_in_payroll(db, wi.feo_category_id, [wi])
                _row_item_form_wish_put_draft = item_form_for_wish_item(wish, wi)
                if _row_item_form_wish_put_draft:
                    apply_item_amounts(wi, _row_item_form_wish_put_draft)
                new_items_to_add.append(wi)
                continue

            payload_ids.add(wi.id)
            _qty_set = 'quantity' in item_data
            _price_set = 'unit_price' in item_data
            _extra_set = 'extra_attrs' in item_data
            _item_form_row_set = 'item_form' in item_data
            _vat_on_top_row_set = 'vat_on_top' in item_data
            if 'product_id' in item_data and old_status in ("draft", "rejected"):
                wi.product_id = item_data['product_id']
            if 'item_type' in item_data and item_data.get('item_type') is not None and old_status in ("draft", "rejected"):
                wi.item_type = default_wish_item_type(item_data)
            if 'country_origin' in item_data and item_data.get('country_origin') and old_status in ("draft", "rejected"):
                wi.country_origin = item_data['country_origin']
            if 'target_column_key' in item_data and item_data['target_column_key'] is not None:
                wi.target_column_key = item_data['target_column_key']
            if 'from_plan' in item_data and item_data['from_plan'] is not None and old_status in ("draft", "rejected"):
                wi.from_plan = bool(item_data['from_plan'])
            if 'item_name' in item_data:
                wi.item_name = item_data['item_name']
            if 'tz_description' in item_data:
                wi.tz_description = item_data['tz_description']
            if _price_set:
                assert_item_price_not_locked(wi, item_data['unit_price'])
                wi.unit_price = item_data['unit_price']
            if _qty_set:
                wi.quantity = item_data['quantity']
            if 'unit' in item_data:
                from app.services.units_okei import normalize_unit as _norm_okei_unit
                _u = item_data['unit']
                wi.unit = _norm_okei_unit(_u) or _u or 'Штука'
            if _extra_set:
                wi.extra_attrs = item_data['extra_attrs'] or {}
            if _item_form_row_set:
                wi.item_form = item_data['item_form']
            if _vat_on_top_row_set:
                wi.vat_on_top = item_data['vat_on_top']
            _row_item_form_wish_put_live = item_form_for_wish_item(wish, wi)
            if _row_item_form_wish_put_live and (_qty_set or _price_set or _extra_set or _item_form_row_set):
                apply_item_amounts(wi, _row_item_form_wish_put_live)
            elif 'total_price' in item_data:
                wi.total_price = item_data['total_price']
            elif _qty_set or _price_set or _vat_on_top_row_set:
                _on_top_wish_live = effective_vat_on_top(wi.vat_on_top, wish.tz_vat_on_top, wish.vat_mode)
                _rate_wish_live = effective_vat_rate(wi.vat_rate, wish.vat_mode, wish.vat_applicable, wish.vat_rate)
                wi.total_price = line_total(wi.quantity, wi.unit_price, rate=_rate_wish_live, on_top=_on_top_wish_live)
            _wi_cat_changing = (
                'feo_category_id' in item_data
                and item_data['feo_category_id'] != wi.feo_category_id
            )
            if _wi_cat_changing and wi.feo_planned_item_id is not None and getattr(wi, "from_plan", False):
                await assert_wish_item_category_from_plan(
                    db, wi, item_data['feo_category_id'], is_advance_report=_is_advance_wish_put,
                )
            if 'feo_category_id' in item_data:
                wi.feo_category_id = item_data['feo_category_id']
            if (
                not bool(getattr(wish, "feo_per_item", False))
                and wish.feo_category_id != _old_header_cat_id_for_sync
                and wish.feo_category_id is not None
            ):
                from app.services.wish_item_category_guard import is_wish_item_plan_locked
                if not is_wish_item_plan_locked(wi):
                    wi.feo_category_id = wish.feo_category_id
                    _wi_cat_changing = True
            if 'feo_planned_item_id' in item_data:
                _new_fpi_id_put = item_data['feo_planned_item_id']
                if _is_advance_wish_put and _new_fpi_id_put is None and wi.feo_planned_item_id is not None:
                    _existing_fpi_put = await db.get(FeoPlannedItem, wi.feo_planned_item_id)
                    if _existing_fpi_put is None or not _existing_fpi_put.auto_created:
                        wi.feo_planned_item_id = None
                else:
                    wi.feo_planned_item_id = _new_fpi_id_put
            if (
                not bool(getattr(wish, "feo_per_item", False))
                and wish.feo_category_id is not None
                and not getattr(wi, "from_plan", False)
            ):
                if wi.feo_category_id != wish.feo_category_id:
                    wi.feo_category_id = wish.feo_category_id
                    _wi_cat_changing = True
            if (_wi_cat_changing or old_status == "draft") and wi.feo_planned_item_id is not None:
                await assert_wish_item_category_from_plan(
                    db, wi, wi.feo_category_id, is_advance_report=_is_advance_wish_put,
                )
                await detach_mismatched_planned_item(
                    db, wi, wi.feo_category_id, is_advance_report=_is_advance_wish_put, preserve_auto_created=True,
                )
            if _wi_cat_changing or old_status == "draft":
                await assert_no_goods_in_payroll(db, wi.feo_category_id, [wi])
            if 'over_plan' in item_data:
                wi.over_plan = item_data['over_plan']
            if 'needed_date' in item_data:
                wi.needed_date = _as_date(item_data['needed_date'])
            if 'vat_rate' in item_data:
                wi.vat_rate = item_data['vat_rate']

        for _new_wi in new_items_to_add:
            wish.items.append(_new_wi)

        # Позиции, которых больше нет в payload (или они обнулены quantity=0), — удаляем физически.
        ids_to_delete = set(existing_items.keys()) - payload_ids
        if ids_to_delete:
            _locked_descr = await _wish_locked_descr(wish.id, db)
            if _locked_descr:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Нельзя удалить позицию заявки: закупка {_locked_descr} уже на этапе "
                        "договора. Отмените закупку вручную в реестре закупок, либо не удаляйте позицию."
                    ),
                )
            # Сироты в закупке: PurchaseItem с FK на удаляемую позицию (ondelete=SET NULL
            # только обнулит связь, но НЕ уберёт строку) — чистим явно во всех до-договорных
            # закупках (wishes/plan_schedule/work_in_progress) и пересчитываем их суммы.
            _linked_purchases = await _wish_linked_purchases(wish.id, db)
            _early_stage_purchases = [
                p for p in _linked_purchases
                if p.status in ("wishes", "plan_schedule", "work_in_progress")
            ]
            _early_stage_purchase_ids = {p.id for p in _early_stage_purchases}
            if _early_stage_purchase_ids:
                await db.execute(
                    delete(PurchaseItem).where(
                        PurchaseItem.wish_item_id.in_(ids_to_delete),
                        PurchaseItem.purchase_id.in_(_early_stage_purchase_ids),
                    )
                )
            _removed_fpi_ids: set[int] = set()
            for _del_id in ids_to_delete:
                _del_wi = existing_items[_del_id]
                if getattr(_del_wi, "feo_planned_item_id", None) is not None and not getattr(_del_wi, "from_plan", False):
                    _removed_fpi_ids.add(_del_wi.feo_planned_item_id)
                wish.items.remove(_del_wi)

        await db.flush()
        if ids_to_delete and _removed_fpi_ids:
            from app.services.plan_autoassign import deactivate_if_orphaned
            _fpi_cleanup_rows = (await db.execute(
                select(FeoPlannedItem).where(FeoPlannedItem.id.in_(_removed_fpi_ids))
            )).scalars().all()
            for _fpi_clean in _fpi_cleanup_rows:
                await deactivate_if_orphaned(db, _fpi_clean)
        if ids_to_delete and _early_stage_purchases:
            from decimal import Decimal as _DecWishDel
            from app.services.purchase_money_writer import recalc_purchase_money
            for _ep in _early_stage_purchases:
                _rem_cnt = (await db.execute(
                    select(func.count(PurchaseItem.id)).where(PurchaseItem.purchase_id == _ep.id)
                )).scalar() or 0
                await recalc_purchase_money(
                    db, _ep, items_total=_DecWishDel("0") if _rem_cnt == 0 else None,
                )
                if _rem_cnt == 0:
                    _ep.planned_quantity = 0
            await db.flush()

    if not _is_advance_wish_put:
        from app.services.feo_effective_category import replace_wish_auto_planned_items_on_category_change
        await replace_wish_auto_planned_items_on_category_change(db, wish, _old_wi_feo_snapshot)

    if _is_advance_wish_put and wish.items:
        from app.services.advance_wish_sync import apply_wish_item_feo_link_to_purchase_item
        from app.services.advance_auto_plan import sync_advance_auto_plan_items
        _wi_map_put = {wi.id: wi for wi in (wish.items or []) if wi.id is not None}
        if _wi_map_put:
            _adv_pis_put = (await db.execute(
                select(PurchaseItem).where(PurchaseItem.wish_item_id.in_(set(_wi_map_put.keys())))
                .order_by(PurchaseItem.id)
            )).scalars().all()
            for _pi_put in _adv_pis_put:
                _wi_put = _wi_map_put.get(_pi_put.wish_item_id)
                if _wi_put is not None:
                    apply_wish_item_feo_link_to_purchase_item(_pi_put, _wi_put)
            if _adv_pis_put:
                await sync_advance_auto_plan_items(
                    _adv_pis_put, wish.feo_category_id, db,
                    note=f"авансовым отчётом (заявка №{wish.id})",
                    per_item_mode=bool(getattr(wish, "feo_per_item", False)),
                )
                for _pi_put in _adv_pis_put:
                    _wi_put = _wi_map_put.get(_pi_put.wish_item_id)
                    if _wi_put is not None:
                        _wi_put.feo_planned_item_id = _pi_put.feo_planned_item_id
                        _wi_put.feo_category_id = _pi_put.feo_category_id

    # W2: re-approval trigger for submitted/approved/converted wishes
    # A1 fix: сбрасываем согласование ТОЛЬКО при изменении существенных полей.
    # Существенные поля = те, что определяют предмет закупки и требуют повторного
    # одобрения согласующих. Несущественные (priority, desired_date, event_id,
    # assigned_to, executor_id, execution_deadline, link) НЕ сбрасывают цепочку.
    if old_status in ("submitted", "approved", "converted"):
        # Дыра 2 исправлена: используем _old_sensitive (снят ДО мутации) вместо
        # _old_wish_values (который содержит только WISH_TRACKED_FIELDS, без quantity/unit/justification).
        _sensitive_changed = any(
            str(_old_sensitive.get(f)) != str(getattr(wish, f, None))
            for f in _APPROVAL_SENSITIVE_FIELDS
        )
        # Дыра 1 исправлена: сравниваем реальное содержимое позиций до/после.
        # Фронт всегда шлёт body.items, поэтому «items is not None» — недостаточное условие.
        # feo_category_id намеренно НЕ входит — привязка к ФЭО/плановой позиции не
        # меняет предмет закупки, это маршрутизация по бюджету (жалоба 2026-08-13).
        _new_items = {
            wi.id: (
                str(wi.item_name or ''),
                str(wi.unit or ''),
                float(wi.quantity or 0),
                float(wi.unit_price or 0),
                float(wi.total_price or 0),
            )
            for wi in (wish.items or [])
        }
        _items_changed = (_old_items != _new_items)

        if _sensitive_changed or _items_changed:
            # Проверяем наличие согласующих ДО смены статуса (старые заявки могли быть одобрены без цепочки)
            from app.models.wish_approval import WishApproval as _WA
            _approver_count = (await db.execute(
                select(func.count()).select_from(_WA).where(_WA.wish_id == wish.id)
            )).scalar() or 0
            if _approver_count == 0:
                raise HTTPException(
                    status_code=409,
                    detail="Заявка уйдёт на повторное согласование, но согласующие не выбраны — "
                           "добавьте хотя бы одного согласующего в разделе «Согласующие».",
                )
            # W2: проверяем плановые даты перед сбросом в submitted (авансовые пропускаем)
            if getattr(wish, 'source', None) != 'advance_report':
                await _ensure_needed_dates(wish, db, wish.items or [], context="submit")
            wish.status = "submitted"
            # Повторная отправка на согласование после правки — старое
            # отклонение больше не актуально (владелец, 2026-08-19).
            wish.rejected_by = None
            wish.rejected_at = None
            wish.rejection_reason = None
            await db.flush()
            await _reset_approvals(wish.id, db)
            # Заявка уходит на ПОВТОРНОЕ согласование — позиции могли измениться,
            # закупка в Плане закупок больше не актуальна, убираем её оттуда. Если что-то
            # уже в работе/договоре — откат запрещаем явно (не молчим, коммита ещё не было).
            await _withdraw_wish_from_plan(wish.id, db, action_text="вернуть на повторное согласование", current_user=current_user)
            requester_name = getattr(current_user, 'full_name', None) or current_user.username
            await _notify_pending_approvers(wish, db, requester_name)

    await db.commit()

    # Phase 31: record EntityChange for each TRACKED_FIELD that changed (D-05..D-09)
    # Only record changes made by OTHER users (D-07: own changes are not highlighted)
    try:
        from app.models.entity_change import EntityChange as _EC
        _changes = []
        for _fname in WISH_TRACKED_FIELDS:
            _old = _old_wish_values.get(_fname)
            _new = getattr(wish, _fname, None)
            _old_s = str(_old) if _old is not None else None
            _new_s = str(_new) if _new is not None else None
            if _old_s != _new_s:
                _changes.append(_EC(
                    entity_type='wish',
                    entity_id=wish.id,
                    field_name=_fname,
                    old_value=_old_s,
                    new_value=_new_s,
                    changed_by_id=current_user.id,
                    changed_by_name=getattr(current_user, 'full_name', None) or current_user.username,
                ))
        if _changes:
            for _c in _changes:
                db.add(_c)
            await db.commit()
    except Exception as _exc:
        import logging as _log
        _log.getLogger(__name__).warning("entity_change record failed for wish: %s", _exc)

    wish = await _load_wish(wish_id, db)
    out = _enrich(wish)
    out.plan_transfer_warnings = _plan_transfer_warnings
    # Владелец (06.10.2026, заявка №115): пересчитываем предупреждение после
    # сохранения — состав/цены позиций только что могли измениться.
    from app.services.wish_tz_warnings import wish_tz_over_plan_warnings
    out.tz_over_plan_warnings = await wish_tz_over_plan_warnings(db, wish)
    return out


@router.delete("/{wish_id}", status_code=204)
async def delete_wish(
    wish_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a draft wish (creator only)."""
    wish = await _load_wish(wish_id, db)

    # ИСПРАВЛЕНИЕ К1 (19.10.2026): _is_saas(account_owner) обходил проверку
    # «автор/статус», но НЕ проверял принадлежность заявки аккаунту владельца —
    # владелец аккаунта Б удалял заявку аккаунта А по известному id. Видимость
    # (get_org_filter теперь ограничивает account_owner его контуром) проверяем
    # ДО бизнес-гейтов, тем же источником, что GET /{wish_id}.
    from app.services.wish_access import ensure_wish_read_access
    await ensure_wish_read_access(wish, current_user, db)

    if not _is_saas(current_user) and wish.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Только автор может удалить заявку")
    if not _is_saas(current_user) and wish.status != "draft":
        raise HTTPException(status_code=400, detail="Можно удалить только черновик")

    # ИСПРАВЛЕНИЕ (29.10.2026): раньше удаление заявки шло через
    # _withdraw_wish_from_plan — тот прятал закупки 'plan_schedule' в скрытый
    # статус 'wishes', но саму заявку всё равно удалял: purchases.wish_id
    # обнулялся каскадом (ON DELETE SET NULL) и закупки 'wishes'/'cancelled'
    # оставались в базе осиротевшими и невидимыми (ни в плане, ни в реестре).
    # Теперь: блокировку «что-то дальше Плана закупок» СОХРАНЯЕМ (владелец,
    # 2026-08-07) — проверяем ДО любых мутаций тем же источником, что
    # _withdraw_wish_from_plan (wish_purchase_delete_blockers, ПРАВИЛО №6).
    # Если блокировки нет — удаляем ВСЕ связанные закупки целиком (не только
    # plan_schedule) той же delete_purchase_core, что DELETE /api/purchases/{id}
    # и сброс разбивки (wish_distribution_reset.py) — вторую реализацию
    # удаления закупки не заводим.
    from app.services.wish_access import wish_purchase_delete_blockers
    from app.routers.purchases import delete_purchase_core

    _purchases = await _wish_linked_purchases(wish.id, db)
    _blockers = wish_purchase_delete_blockers(_purchases)
    if _blockers:
        raise HTTPException(
            status_code=409,
            detail=(
                "Заявку нельзя удалить: закупка " + "; ".join(_blockers)
                + ". Сначала отмените её в реестре закупок."
            ),
        )

    for _p in _purchases:
        await delete_purchase_core(_p, db)

    await db.delete(wish)
    await db.commit()
