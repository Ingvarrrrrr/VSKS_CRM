import difflib
from types import SimpleNamespace
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy import select, func, delete
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.contractor import Contractor
from app.models.contract import Contract
from app.models.subsidy import Subsidy
from app.models.product import Product
from app.models.feo_category import FeoCategory
from app.schemas.schemas import PurchaseCreate, PurchaseOut, PurchaseOutFull
from app.models.subsidy_allocation import PurchaseSubsidyAllocation
from app.auth.jwt import get_current_user, get_single_org_id, ADMIN_ROLES, OWNER_ROLES
# build_visibility_clause/get_visible_user_ids/get_visible_subsidy_ids/get_org_filter —
# видимость списка закупок вынесена в app.services.purchase_list_visibility
# (ПРАВИЛО №6, перф-задача 21.10.2026); этот модуль зовёт их локально там, где
# нужно (см. update_purchase ниже — свой re-import get_visible_subsidy_ids).
from app.utils.coerce import coerce_patch_value
from app.models.user import User
from app.routers.contracts import ensure_contract_linked
from app.routers.purchase_budget import _check_budget, _assign_framework_seq, FRAMEWORK_TYPES
from app.services.feo_plan import assert_no_unapproved_excess, assert_tz_not_over_plan, assert_tz_batch_not_over_plan, compute_feo_plan_tree
# Владелец (2026-09-02): превышение ТЗ над её КОНКРЕТНОЙ плановой позицией — на
# путях «заявка/авансовый отчёт/СЗ создаёт закупку» (create_purchase) и «прямое
# редактирование закупки» (update_purchase, PUT) — больше не 409, регистрируется
# как запрос на согласование (см. докстринг app/services/tz_excess_approval.py).
# patch_purchase_item (точечная правка ОДНОЙ позиции) и split (разбивка позиции)
# — в app/routers/purchase_items_edit.py — НЕ тронуты — там жёсткий отказ, как
# и раньше (см. отчёт задачи 16-XX, разрезание этого файла на модули).
from app.services.tz_excess_approval import (
    collect_tz_over_plan_violations, register_tz_excess_approvals, assert_no_pending_tz_excess,
)
from app.services.type_excess_approval import (
    collect_type_excess_violations, register_type_excess_approvals,
)
# Владелец (2026-08-12, «закупка сама становится планом»): та же логика
# автозаведения плановой позиции, что и в wishes.py, нужна и здесь — для
# закупок, созданных/меняемых в обход заявки (см. вызов ниже в update_purchase;
# patch_purchase_item использует свою копию импорта в
# app/routers/purchase_items_edit.py). См. app/services/plan_autoassign.py.
from app.services.plan_autoassign import auto_assign_planned_items
from app.services import acceptance_docs as _acc_docs
# Правка прод-инцидента (сессия 2026-09-01): PUT ниже удаляет и пересоздаёт
# ВСЕ PurchaseItem закупки — ON DELETE SET NULL рвёт ContractItem.source_item_id.
# relink_contract_items восстанавливает связь после пересоздания, см. docstring
# в app/services/contract_item_link.py — там же полный диагноз.
from app.services.contract_item_link import relink_contract_items, build_purchase_item_id_map
from app.services.feo_item_lock import assert_item_price_not_locked
from app.services.product_catalog_match import find_exact_product
from app.services.item_forms import item_form_for_purchase_item
from app.services.item_amounts import apply_item_amounts
from app.services.item_types import normalize_item_type
from typing import List, Optional
from pydantic import BaseModel
from decimal import Decimal
from datetime import datetime, date
# Разрезание монолита (Правило №5, сессия 2026-09-06): _purchase_to_full/
# _item_to_out (сериализация), _compute_purchase_feo_excess/
# _compute_purchase_feo_mismatch/_item_feo_mismatch/_category_within/
# _reset_incompatible_item_feo_links (проверки дерева ФЭО) и
# _create_plan_graph_version (снапшот плана) вынесены в app/services/ —
# единственный источник каждой из них (ПРАВИЛО №6), это ядро и остальные
# routers/purchase_*.py их переиспользуют, а не считают заново.
from app.services.purchase_serializers import _item_to_out, _purchase_to_full, items_out_with_contractor_map
from app.services.item_contractor import set_item_contractor
from app.services.purchase_contract_header import (
    CONTRACT_HEADER_FIELDS,
    is_framework_contract,
    sync_single_contract_from_purchase,
)
from app.services.purchase_ceiling_block import compute_purchase_ceiling_block, PRE_CONTRACT_STATUSES as _CEILING_PRE_CONTRACT_STATUSES
from app.services.purchase_feo_checks import (
    _compute_purchase_feo_excess, _compute_purchase_feo_mismatch, _item_feo_mismatch,
    _category_within, _reset_incompatible_item_feo_links,
)
from app.services.plan_graph_versions import _create_plan_graph_version
# Дубли строк ТЗ (21.09, corrections-21-09.md W3) и возврат закупки в заявку —
# под-роутеры БЕЗ своего prefix (Правило №5, образец: dashboard_charts.py →
# dashboard_type_drill.router): полный путь = "/api/purchases" (этот router)
# + путь эндпоинта в дочернем файле. routes.py не трогается.
from app.routers.purchase_tz import router as purchase_tz_router
from app.routers.purchase_return import router as purchase_return_router
from app.routers.purchase_correction import router as purchase_correction_router
# Перф (прод-жалоба 27.10.2026, «закупки падают с 500 после 12-15с»):
# request-scoped кэш compute_account_contour_org_ids (ПРАВИЛО №6, см. её
# докстринг в app/auth/account_contour_cache.py) — apply_purchase_visibility
# ниже резолвит иерархию видимости несколько раз за один запрос, каждый раз
# пересчитывая контур ОДНИХ И ТЕХ ЖЕ org_id. Декоратор не меняет формулу
# видимости ни на символ, только избавляет от повторного счёта в пределах
# ЭТОГО HTTP-запроса.
from app.auth.account_contour_cache import with_account_contour_cache

router = APIRouter(prefix="/api/purchases", tags=["purchases"])
router.include_router(purchase_tz_router)
router.include_router(purchase_return_router)
router.include_router(purchase_correction_router)

# Phase 31: fields tracked for diff-highlighting (D-05..D-09)
PURCHASE_TRACKED_FIELDS: set[str] = {
    "subject", "contractor_id", "planned_total_price",
    "status", "subsidy_id", "contract_number", "contract_date",
}


async def _sync_purchase_from_contract(p: Purchase, db: AsyncSession):
    """Когда установлен contract_id — копируем number/date/contract_type/contractor_id из contracts в purchases.

    Поля в purchases являются денормализованным снапшотом (для list-view без JOIN),
    но при наличии FK должны строго следовать связанному контракту.

    Phase 26-lll: contractor_id ОБЯЗАТЕЛЬНО синхронизируется — иначе в реестре
    закупок колонка «Контрагент» пустая (—), хотя в договоре контрагент есть.

    2026-09-07 (прод, группа D7): каждое поле копируется ТОЛЬКО если у Contract
    оно непустое (if c.number / if c.date / if c.contract_type / if c.contractor_id
    ниже) — пустое поле Contract НИКОГДА не затирает уже заполненный кэш на
    закупке (иначе первый же вызов после привязки договора без даты стёр бы
    contract_date, заполненную раньше вручную/импортом — см. миграцию
    y7a9c1e3g5i7, тот же принцип на стороне SQL-бэкфилла).
    """
    if not p.contract_id:
        return
    c = await db.get(Contract, p.contract_id)
    if not c:
        return
    if c.number:
        p.contract_number = c.number.strip()
    if c.date:
        p.contract_date = c.date
    if c.contract_type:
        p.purchase_contract_type = c.contract_type
    if c.contractor_id is not None and getattr(p, "purchase_method", None) != 'advance':
        p.contractor_id = c.contractor_id
    if c.end_date is not None:
        p.contract_end_date = c.end_date


async def _has_purchase_write_access(user: User, db: AsyncSession) -> bool:
    """True for any authenticated user.

    Дизайн: доступ к конкретной закупке гейтится через org_filter +
    _get_visible_user_ids в list_purchases. GET /{pid} вообще без auth — кто
    смог прочесть, тот может и сохранить (autosave PATCH). Бизнес-проверки
    (статус-переходы, согласование) — отдельные эндпоинты с require_action.

    Раньше эта функция гейтила MANAGER_ROLES + user_org_access — но у юзеров
    созданных давно (до Phase 17.1) могло не быть ни role, ни UOA-row,
    ни org_id (data-issue), что приводило к 403 при autosave формы закупки.
    """
    return user is not None


def is_framework_head(p) -> bool:
    """Истинно для рамочной ГОЛОВЫ договора: purchase_contract_type в
    FRAMEWORK_TYPES (framework_cumulative / framework_with_amount) И
    parent_purchase_id IS NULL (сама голова, не дочерняя закупка внутри
    рамочного — у дочерних позиции договора обязательны как обычно).

    Владелец (2026-08-31, «рамочные договора без закупок внутри должны
    согласовываться и печататься»): у головы может ещё не быть закупок
    внутри, но договор уже заключён на общую сумму (Purchase.contract_price) —
    вместо списка ContractItem. Единый источник истины для этой проверки:
    раньше purchases.py и purchase_transitions.py проверяли значение
    'framework_limited', которого в реальных данных НЕТ ВООБЩЕ (framework_
    cumulative — 11 закупок, framework_with_amount — 1, framework_limited —
    0; фронт шлёт именно 'framework_with_amount') — из-за этого рамочная
    голова нигде не распознавалась как рамочная, и её contract_price
    затирался суммой позиций при переходе в «Заключён договор». Теперь оба
    места (и documents.py) используют этот единственный хелпер, чтобы
    значения больше не могли разъехаться.
    """
    return (
        getattr(p, "purchase_contract_type", None) in FRAMEWORK_TYPES
        and getattr(p, "parent_purchase_id", None) is None
    )


async def _auto_match_feo_item(
    item_name: str,
    purchase_subsidy_id: Optional[int],
    purchase_feo_category_id: Optional[int],
    db: AsyncSession,
) -> Optional[tuple]:
    """
    Find best matching FeoPlannedItem for item_name.
    Returns (feo_planned_item_id, matched_name, confidence) or None.
    Threshold: 0.6.
    """
    from app.models.feo_planned_item import FeoPlannedItem as _FPI
    from app.models.feo_category import FeoCategory as _FC

    if not item_name:
        return None

    if purchase_feo_category_id:
        q = select(_FPI).where(
            _FPI.feo_category_id == purchase_feo_category_id,
            _FPI.is_active == True,
        )
    elif purchase_subsidy_id:
        q = (
            select(_FPI)
            .join(_FC, _FPI.feo_category_id == _FC.id)
            .where(_FC.subsidy_id == purchase_subsidy_id, _FPI.is_active == True)
        )
    else:
        return None

    candidates = (await db.execute(q)).scalars().all()
    if not candidates:
        return None

    name_lower = item_name.lower().strip()
    best_score = 0.0
    best_item = None
    for cand in candidates:
        score = difflib.SequenceMatcher(
            None, name_lower, cand.name.lower().strip()
        ).ratio()
        if score > best_score:
            best_score = score
            best_item = cand

    if best_score >= 0.6 and best_item is not None:
        return (best_item.id, best_item.name, round(best_score, 2))
    return None




# Status workflow
STATUS_ORDER = ["wishes", "plan_schedule", "work_in_progress", "contracted", "ordered", "delivered", "paid"]
VALID_SUBSTATUSES = ("tz_forming", "kp_collecting", "on_platform", "contractor_negotiations", "contract_signing")


@router.get("/", response_model=List[PurchaseOutFull])
@with_account_contour_cache
async def list_purchases(
    contract_id: Optional[int] = Query(None),
    feo_category_id: Optional[int] = Query(None),
    subsidy_id: Optional[int] = Query(None),
    org_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    purchase_method: Optional[str] = Query(None),
    purchase_basis: Optional[str] = Query(None),
    framework_seq: Optional[int] = Query(None),
    vehicle_id: Optional[int] = Query(None),
    wish_id: Optional[int] = Query(None),
    limit: Optional[int] = Query(None),
    scope: Optional[str] = Query(None),
    with_feo_excess: bool = Query(
        False,
        description=(
            "Владелец (2026-08-12): значок «закупка создаёт превышение плана ФЭО» — "
            "считается ОПЦИОНАЛЬНО (compute_feo_plan_tree по субсидиям видимой страницы, "
            "не N+1, но заметно тяжелее обычного списка), фронт запрашивает явно."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.subsidy import Subsidy
    q = select(Purchase).options(
        selectinload(Purchase.contractor),
        selectinload(Purchase.feo_category),
        selectinload(Purchase.items).selectinload(PurchaseItem.product),
        selectinload(Purchase.items).selectinload(PurchaseItem.event),
        selectinload(Purchase.files),
        selectinload(Purchase.event),
        # ПРАВИЛО №6 (группа D7): сериализатор берёт шапку договора (number/
        # date/type/contractor_id) из Contract, когда contract_id задан — см.
        # app.services.purchase_contract_header. selectinload — 1 доп.
        # запрос на всю страницу, не N+1.
        selectinload(Purchase.contract),
    )
    # ПРАВИЛО №6 (перф-задача 21.10.2026): видимость/scope/org — единая
    # функция app.services.purchase_list_visibility.apply_purchase_visibility,
    # которой также пользуется GET /api/purchases/ceiling-badges ниже (та же
    # формула, не вторая копия). None → org_id вне доступа пользователя,
    # как и раньше — пустой список.
    from app.services.purchase_list_visibility import apply_purchase_visibility
    q = await apply_purchase_visibility(q, current_user, db, scope=scope, org_id=org_id)
    if q is None:
        return []
    if contract_id:
        q = q.where(Purchase.contract_id == contract_id)
    if feo_category_id:
        # Фильтр по всему поддереву: закупки часто привязаны к дочерним категориям
        from app.routers.feo_categories import _collect_subtree_ids
        _sub_ids = await _collect_subtree_ids(feo_category_id, db)
        q = q.where(Purchase.feo_category_id.in_(_sub_ids))
    if subsidy_id:
        q = q.where(Purchase.subsidy_id == subsidy_id)
    if status:
        # Обратная совместимость: confirmed упразднён, маппируем в work_in_progress
        if status == "confirmed":
            status = "work_in_progress"
        q = q.where(Purchase.status == status)
    if purchase_method:
        q = q.where(Purchase.purchase_method == purchase_method)
    if purchase_basis:
        q = q.where(Purchase.purchase_basis == purchase_basis)
    if framework_seq is not None:
        q = q.where(Purchase.framework_seq == framework_seq)
    if vehicle_id is not None:
        q = q.where(Purchase.vehicle_id == vehicle_id)
    if wish_id is not None:
        q = q.where(Purchase.wish_id == wish_id)
    # Владелец (решение 21.09, corrections-21-09.md П1): родительские записи
    # разделённых закупок скрыты из реестра СОВСЕМ, включая явный запрос
    # ?status=split — раньше это был единственный способ их увидеть (ссылка
    # из SubsidyDeleteDialog.vue, убрана вместе с этой правкой). Условие
    # больше не смотрит на входной status: если он всё же равен 'split'
    # (старая закладка/ссылка), фильтр выше (Purchase.status == status) и этот
    # взаимно исключают друг друга — результат пуст, а не список родителей.
    # Единственное место, определяющее видимость Purchase.status='split'
    # (Правило №6) — subsidy_delete_impact.py считает эти закупки отдельно,
    # но в реестр их не возвращает. Этот фильтр и право «Видеть ФОТ»
    # (exclude_hidden_payroll_purchases) теперь внутри apply_purchase_visibility
    # выше — второй раз их здесь не применяем (ПРАВИЛО №6).
    # Владелец (2026-08-21, дефект «отцеплённая закупка»): скрытые закупки
    # (status='wishes' — ещё не прошли гейт одобрения заявки ИЛИ принудительно
    # возвращены обратно через force_wish_status/_withdraw_wish_from_plan) не
    # должны попадать в реестр закупок — план они не расходуют, «не в работе»
    # (см. wishes.py._withdraw_wish_from_plan). Ограничено scope="purchases" —
    # ЕДИНСТВЕННЫЙ сценарий, которым пользуется реестр (OrdersView.vue грузит
    # /purchases/?scope=purchases, см. docstring duplicate_groups выше). Другие
    # места, где 'wishes' показывается НАМЕРЕННО (my-tasks/kanban «Желания
    # сотрудников», PlanView.vue scope=plan со справочным draft-чипом,
    # purchase_export.py, dashboard-виджеты), используют другие
    # запросы/scope и этим фильтром не затрагиваются. Явный status=wishes
    # запрос выполняем как есть (задан пользователем).
    if scope == "purchases" and status != "wishes":
        q = q.where(Purchase.status != "wishes")
    if search:
        # Владелец (2026-09-20): поиск и по шапке закупки, и по наименованиям
        # её позиций (purchase_items/contract_items) — единая сборка условия,
        # см. докстринг app/services/purchase_search.py (Правило №6).
        from app.services.purchase_search import build_purchase_search_clause
        q = q.where(build_purchase_search_clause(search))
    q = q.order_by(Purchase.id.desc())
    if limit:
        q = q.limit(limit)
    result = await db.execute(q)
    purchases = result.scalars().all()

    # Перф (владелец, 27.09.2026, «закупки грузятся долго»): справочник
    # контрагентов — 51к строк локально — раньше грузился ЦЕЛИКОМ на каждый
    # вызов реестра. Сужаем до id, реально встречающихся на этой странице
    # (шапка + контрагент договора + контрагенты позиций), тот же приём, что
    # и в items_out_with_contractor_map (ПРАВИЛО №6, не заводим вторую формулу).
    _cids: set[int] = set()
    for _p in purchases:
        if _p.contractor_id:
            _cids.add(_p.contractor_id)
        if _p.contract_id and _p.contract and _p.contract.contractor_id:
            _cids.add(_p.contract.contractor_id)
        for _it in (_p.items or []):
            if _it.contractor_id:
                _cids.add(_it.contractor_id)
    contractors: dict = {}
    contractor_inns: dict = {}
    if _cids:
        contractors_r = await db.execute(
            select(Contractor.id, Contractor.name, Contractor.inn).where(Contractor.id.in_(_cids))
        )
        for _cid, _cname, _cinn in contractors_r.all():
            contractors[_cid] = _cname
            contractor_inns[_cid] = _cinn
    subsidies_r = await db.execute(select(Subsidy))
    _all_subsidies_list = subsidies_r.scalars().all()
    subsidies = {s.id: s.name for s in _all_subsidies_list}
    # «Копия субсидии для экспериментов» (план breezy-mixing-lovelace.md, Часть Б):
    # чип «копия» в реестре закупок.
    subsidy_sandbox_map = {s.id: bool(s.is_sandbox) for s in _all_subsidies_list}

    # Batch-fetch reimbursement user names
    ru_ids = [p.reimbursement_user_id for p in purchases if p.reimbursement_user_id]
    ru_map: dict = {}
    if ru_ids:
        res = await db.execute(select(User.id, User.full_name).where(User.id.in_(ru_ids)))
        ru_map = {uid: name for uid, name in res.all()}

    # Остановка закупки (владелец, 2026-08-13): batch-fetch имён остановивших
    # (full_name или username, как для остальных «кто сделал» полей) — одним
    # запросом на всю страницу, без N+1.
    su_ids = [p.stopped_by for p in purchases if p.stopped_by]
    su_map: dict = {}
    if su_ids:
        res = await db.execute(select(User.id, User.full_name, User.username).where(User.id.in_(su_ids)))
        su_map = {uid: (fn or un) for uid, fn, un in res.all()}

    # «Без ТЗ» (владелец, 30.09) — batch-fetch имени согласующего, разрешившего
    # закупку без технического задания (Purchase.tz_waived_by_user_id), тот же
    # приём, что и su_map выше.
    tzw_ids = [p.tz_waived_by_user_id for p in purchases if p.tz_waived_by_user_id]
    tz_waived_by_map: dict = {}
    if tzw_ids:
        res = await db.execute(select(User.id, User.full_name, User.username).where(User.id.in_(tzw_ids)))
        tz_waived_by_map = {uid: (fn or un) for uid, fn, un in res.all()}

    # Владелец (30.09): фолбэк «Контрагент» авансового отчёта, когда получатель
    # возмещения ещё не выбран — автор/инициатор (Purchase.service_note_by), см.
    # app.services.purchase_contractor_display.display_contractor_name. Тот же
    # batch-приём, что и su_map/tz_waived_by_map выше, без N+1.
    sn_ids = [p.service_note_by for p in purchases if p.service_note_by]
    sn_map: dict = {}
    if sn_ids:
        res = await db.execute(select(User.id, User.full_name, User.username).where(User.id.in_(sn_ids)))
        sn_map = {uid: (fn or un) for uid, fn, un in res.all()}

    # Batch-fetch last receipt date for advance purchases
    from app.models.purchase_receipt import PurchaseReceipt
    adv_ids = [p.id for p in purchases if p.purchase_method == 'advance']
    receipt_map: dict = {}
    if adv_ids:
        res = await db.execute(
            select(PurchaseReceipt.purchase_id, func.max(PurchaseReceipt.receipt_datetime))
            .where(PurchaseReceipt.purchase_id.in_(adv_ids))
            .group_by(PurchaseReceipt.purchase_id)
        )
        receipt_map = {pid: dt for pid, dt in res.all()}

    # phase26-m: batch-load framework_contract_total (max_amount or SUM(contract_price))
    framework_contract_ids = {
        p.contract_id for p in purchases
        if p.contract_id and p.purchase_contract_type in ('framework_cumulative', 'framework_with_amount')
    }
    display_total_by_contract: dict = {}
    if framework_contract_ids:
        contracts_r = await db.execute(
            select(Contract.id, Contract.max_amount).where(Contract.id.in_(framework_contract_ids))
        )
        contracts_by_id = {row[0]: row[1] for row in contracts_r.all()}
        for cid in framework_contract_ids:
            max_amount = contracts_by_id.get(cid)
            if max_amount is not None:
                display_total_by_contract[cid] = max_amount
            else:
                # ПРАВИЛО №6 (2026-09-05): единый расчёт суммы закупки —
                # effective_amount_expr() вместо отдельной COALESCE-цепочки
                # (раньше не совпадала с purchase_amounts()/dashboard.py и т.д.).
                from app.services.purchase_amounts import effective_amount_expr as _eff_expr
                sum_r = await db.execute(
                    select(func.coalesce(func.sum(_eff_expr()), Decimal("0"))).where(Purchase.contract_id == cid)
                )
                display_total_by_contract[cid] = sum_r.scalar() or Decimal("0")

    # Phase 31: batch unseen_fields/unseen_changes_count (2 queries, no N+1) (D-05..D-09)
    purchase_ids = [p.id for p in purchases]
    unseen_map: dict[int, list[str]] = {}
    try:
        from app.routers.entity_changes import get_unseen_map as _get_unseen_map
        unseen_map = await _get_unseen_map(db, 'purchase', purchase_ids, current_user.id)
    except Exception as _exc:
        import logging as _log
        _log.getLogger(__name__).warning("unseen purchase map failed: %s", _exc)

    # Phase 31-04: batch contract_conflict — Purchase.contract уже загружен
    # selectinload'ом выше (см. q.options), доп. запроса не нужно.
    contract_data_map: dict[int, tuple] = {
        p.contract_id: (p.contract.number, p.contract.date)
        for p in purchases if p.contract_id and p.contract is not None
    }

    # Перф (владелец, 21.10.2026, «список грузится ~3,5 с, 1,6 с — только ради
    # значка потолка»): compute_purchase_ceiling_block (и дерево ФЭО под него)
    # здесь БОЛЬШЕ НЕ СЧИТАЕТСЯ — ни безусловно (как было с 20.10), ни под
    # with_feo_excess. Список отдаёт ceiling_blocked/ceiling_over_amount как
    # None/False (дефолт _purchase_to_full без ceiling_map) — значок догружает
    # фронт отдельным батч-запросом GET /api/purchases/ceiling-badges (ниже в
    # этом файле), который зовёт ТУ ЖЕ compute_purchase_ceiling_block
    # (ПРАВИЛО №6, второй формулы нет). Карточка (get_purchase) считает значок
    # как и раньше — не трогаем.
    _subsidy_ids_on_page = list({p.subsidy_id for p in purchases if p.subsidy_id})

    _feo_excess_map: dict = {}
    if with_feo_excess and purchases:
        _shared_tree = await compute_feo_plan_tree(db, _subsidy_ids_on_page) if _subsidy_ids_on_page else {}
        _feo_excess_map = await _compute_purchase_feo_excess(db, purchases, tree=_shared_tree)

    # Владелец (2026-09-02): «уведомление глобально, если позиция категории ФЭО
    # вверху и в каждом товаре не соответствует друг другу — об этом должен быть
    # алярм прям стоять». В отличие от feo_excess — считается ВСЕГДА (не под
    # флагом), одним батч-проходом на весь список (_compute_purchase_feo_mismatch),
    # чтобы в реестре можно было пометить строку без открытия карточки.
    _feo_mismatch_map: dict = {}
    if purchases:
        _feo_mismatch_map = await _compute_purchase_feo_mismatch(db, purchases)

    # ПРАВИЛО №6 (2026-09-05): единый расчёт суммы закупки для всего списка —
    # 1 bulk-загрузка (см. load_purchase_amounts, без N+1), не по одному запросу
    # на закупку.
    from app.services.purchase_amounts import load_purchase_amounts as _load_purchase_amounts
    _amounts_map = await _load_purchase_amounts(db, purchase_ids) if purchase_ids else {}
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` — расчёт
    # (app.services.purchase_economy, batch на всю страницу, без N+1).
    from app.services.purchase_economy import purchase_economy_bulk as _purchase_economy_bulk_list
    _economy_map_list = await _purchase_economy_bulk_list(db, purchase_ids) if purchase_ids else {}
    from app.services.article_mismatch_check import build_purchase_statement_mismatches as _build_stmt_mismatches
    _statement_mismatch_map = await _build_stmt_mismatches(db, purchases) if purchases else {}

    result_rows = []
    for p in purchases:
        out = _purchase_to_full(
            p, contractors, subsidies, contractor_inns=contractor_inns, receipt_map=receipt_map,
            ru_map=ru_map, su_map=su_map, feo_excess_map=_feo_excess_map,
            feo_mismatch_map=_feo_mismatch_map, amounts_map=_amounts_map, contract=p.contract,
            tz_waived_by_map=tz_waived_by_map, sn_map=sn_map,
            economy_map=_economy_map_list, subsidy_sandbox_map=subsidy_sandbox_map,
            statement_article_mismatch_map=_statement_mismatch_map,
            # Перф (21.10.2026, п.3): реестр не показывает описание позиции —
            # не сериализуем тяжёлые текстовые поля (product_description/
            # product_description_44fz/effective_tz_description). Карточка
            # (get_purchase ниже) передаёт light_items=False (дефолт) — там
            # эти поля нужны (PurchaseHeader.vue/TzRowsSection.vue и т.д.).
            light_items=True,
        )
        if p.contract_id and p.purchase_contract_type in ('framework_cumulative', 'framework_with_amount'):
            out.framework_contract_total = display_total_by_contract.get(p.contract_id)
        _unseen = unseen_map.get(p.id, [])
        out.unseen_fields = _unseen
        out.unseen_changes_count = len(_unseen)
        # contract_conflict: purchase has linked contract but copy of number/date doesn't match
        if p.contract_id and p.contract_id in contract_data_map:
            c_number, c_date = contract_data_map[p.contract_id]
            out.contract_conflict = (
                (c_number is not None and p.contract_number != c_number)
                or (c_date is not None and p.contract_date != c_date)
            )
        result_rows.append(out)
    return result_rows


async def load_purchase_for_out(db: AsyncSession, pid: int) -> Purchase | None:
    """Единая загрузка Purchase со всеми eager-loads, нужными сериализатору
    ответа (ПРАВИЛО №6 — один механизм для GET/POST/PUT, QA round 2).

    _item_to_out дереференсит PurchaseItem.product (product_name/photo_url/
    description); PurchaseOut/PurchaseOutFull — Purchase.files. Без явного
    selectinload любой такой доступ ПОСЛЕ commit()/refresh() (например, PUT
    удаляет и пересоздаёт items, затем сериализует ответ) ловит MissingGreenlet —
    лениво подгружаемая relationship вне greenlet asyncpg (прод-инцидент на
    закупке 856, воспроизведён 3× для позиций с product_id). GET /{pid}, POST /
    и PUT /{pid} обязаны звать именно эту функцию перед сборкой ответа, не
    заводить свою копию списка selectinload.
    """
    result = await db.execute(
        select(Purchase)
        .options(
            selectinload(Purchase.contractor),
            selectinload(Purchase.feo_category),
            selectinload(Purchase.items).selectinload(PurchaseItem.product),
            selectinload(Purchase.items).selectinload(PurchaseItem.event),
            selectinload(Purchase.files),
            selectinload(Purchase.event),
            selectinload(Purchase.reimbursement_user),
            selectinload(Purchase.stopped_by_user),
            selectinload(Purchase.tz_waived_by_user),
            selectinload(Purchase.service_note_author),
            # ПРАВИЛО №6 (группа D7): см. list_purchases выше — тот же источник
            # шапки договора.
            selectinload(Purchase.contract),
        )
        .where(Purchase.id == pid)
    )
    return result.scalar_one_or_none()


@router.get("/ceiling-badges")
@with_account_contour_cache
async def purchase_ceiling_badges(
    scope: Optional[str] = Query("purchases"),
    org_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """GET /api/purchases/ceiling-badges — лёгкая ручка значка «Стоит: план
    субсидии выше ФЭО» (владелец, 21.10.2026, перф-решение: GET /api/purchases/
    больше не считает этот значок сама, см. докстринг в list_purchases выше).
    Возвращает {"<purchase_id>": over_amount, ...} ТОЛЬКО для закупок со
    значком — реестр (OrdersView.vue/useOrdersData.ts) догружает её отдельно
    ПОСЛЕ основного списка и сам проставляет чип в строках.

    ПРАВИЛО №6: видимость — та же формула, что у списка
    (app.services.purchase_list_visibility.apply_purchase_visibility), сам
    значок — та же функция, что и у карточки (compute_purchase_ceiling_block,
    app/services/purchase_ceiling_block.py), второй расчёт не заводим.
    Колонки — только id/subsidy_id/status (без selectinload: функции они не
    нужны), дерево ФЭО строится один раз по субсидиям закупок в
    PRE_CONTRACT_STATUSES (обычно подмножество субсидий страницы), не по всем
    субсидиям сразу — поэтому дешевле полного списка.

    Регистрация ДО /{pid} ниже — иначе "ceiling-badges" перехватился бы как
    pid.
    """
    from app.services.purchase_list_visibility import apply_purchase_visibility

    q = select(Purchase.id, Purchase.subsidy_id, Purchase.status).where(
        Purchase.status.in_(_CEILING_PRE_CONTRACT_STATUSES)
    )
    q = await apply_purchase_visibility(q, current_user, db, scope=scope, org_id=org_id)
    if q is None:
        return {}
    rows = (await db.execute(q)).all()
    if not rows:
        return {}
    subsidy_ids = list({r.subsidy_id for r in rows if r.subsidy_id})
    tree = await compute_feo_plan_tree(db, subsidy_ids) if subsidy_ids else {}
    ceiling_map = await compute_purchase_ceiling_block(db, rows, tree=tree)
    return {
        str(pid): data["ceiling_over_amount"]
        for pid, data in ceiling_map.items()
        if data.get("ceiling_blocked")
    }


@router.get("/{pid}", response_model=PurchaseOutFull)
async def get_purchase(pid: int, db: AsyncSession = Depends(get_db), current_user=Depends(get_current_user)):
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): видимость по id = видимость в списке —
    # см. backend/app/auth/object_visibility.py (переиспользует тот же
    # build_visibility_clause/get_visible_subsidy_ids, что list_purchases).
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    p = await load_purchase_for_out(db, pid)
    if not p:
        raise HTTPException(404, "Not found")

    # Phase 26-Z-bootstrap: для advance закупок — silent idempotent recompute если
    # есть чеки и items с NULL contractor_id ИЛИ receipts без записи в acceptance_docs.
    if p.purchase_method == 'advance':
        try:
            from sqlalchemy import select as _sel
            from app.models.purchase_receipt import PurchaseReceipt as _PR
            from app.models.purchase_item import PurchaseItem as _PI
            receipts_count = (await db.execute(
                _sel(func.count(_PR.id)).where(_PR.purchase_id == pid)
            )).scalar() or 0
            if receipts_count > 0:
                null_items_count = (await db.execute(
                    _sel(func.count(_PI.id)).where(
                        _PI.purchase_id == pid,
                        _PI.contractor_id.is_(None),
                    )
                )).scalar() or 0
                current_docs = p.acceptance_docs or []
                receipt_ids_in_docs = {d.get("receipt_id") for d in current_docs if isinstance(d, dict) and d.get("receipt_id")}
                receipt_ids_actual = set((await db.execute(
                    _sel(_PR.id).where(_PR.purchase_id == pid)
                )).scalars().all())
                # Mismatch detection: позиция привязана к чеку, но контрагент не из этого чека
                mismatch_count = 0
                linked_items_q = await db.execute(
                    _sel(_PI).where(
                        _PI.purchase_id == pid,
                        _PI.receipt_id.is_not(None),
                    )
                )
                for _it in linked_items_q.scalars().all():
                    _r = await db.get(_PR, _it.receipt_id)
                    if not _r or not _r.seller_inn:
                        continue
                    if _it.contractor_inn != _r.seller_inn:
                        mismatch_count += 1
                        break  # достаточно одного для триггера
                # Phase 26-DD: receipts с raw_json items, но 0 PurchaseItem с этими receipt_id
                from app.routers.purchase_receipts import _extract_items as _ext_items
                orphan_receipts = 0
                if receipt_ids_actual:
                    for _rid in receipt_ids_actual:
                        _r = await db.get(_PR, _rid)
                        if not _r:
                            continue
                        _has_items = (await db.execute(
                            _sel(func.count(_PI.id)).where(_PI.receipt_id == _rid)
                        )).scalar() or 0
                        if _has_items == 0:
                            _raw_items = _ext_items(_r.raw_json or {})
                            if _raw_items:
                                orphan_receipts += 1
                                break
                need_recompute = bool(null_items_count) or bool(receipt_ids_actual - receipt_ids_in_docs) or bool(mismatch_count) or bool(orphan_receipts)
                if need_recompute:
                    from app.routers.purchase_receipts import _recompute_from_receipts_core
                    await _recompute_from_receipts_core(pid, db)
                    # Re-fetch p после recompute — тот же единый загрузчик
                    # (load_purchase_for_out), не своя копия options.
                    p = await load_purchase_for_out(db, pid)
        except Exception as _re:
            import logging as _lg
            _lg.getLogger(__name__).warning(f"auto-recompute on GET /purchases/{pid} skipped: {_re}")

    subsidies_r = await db.execute(select(Subsidy))
    _all_subsidies_list_single = subsidies_r.scalars().all()
    subsidies = {s.id: s.name for s in _all_subsidies_list_single}
    subsidy_sandbox_map_single = {s.id: bool(s.is_sandbox) for s in _all_subsidies_list_single}
    # Перф (владелец, 27.09.2026, «закупка грузится 10 сек»): раньше здесь был
    # select(Contractor) БЕЗ фильтра — весь справочник контрагентов (51к строк
    # локально, десятки колонок каждая) ради ОДНОЙ карточки, которой нужны
    # имя/ИНН по паре конкретных id (шапка + контрагент договора + контрагенты
    # позиций). Тот же приём точечной выборки уже применяется в
    # items_out_with_contractor_map (purchase_serializers.py, POST/PUT-путь) —
    # переиспользуем его здесь, второй формулы не заводим (ПРАВИЛО №6).
    _cids_single: set[int] = set()
    if p.contractor_id:
        _cids_single.add(p.contractor_id)
    if p.contract_id and p.contract and p.contract.contractor_id:
        _cids_single.add(p.contract.contractor_id)
    for _it in (p.items or []):
        if _it.contractor_id:
            _cids_single.add(_it.contractor_id)
    contractors: dict = {}
    contractor_inns_single: dict = {}
    if _cids_single:
        contractors_r = await db.execute(
            select(Contractor.id, Contractor.name, Contractor.inn).where(Contractor.id.in_(_cids_single))
        )
        for _cid, _cname, _cinn in contractors_r.all():
            contractors[_cid] = _cname
            contractor_inns_single[_cid] = _cinn
    alloc_r = await db.execute(
        select(PurchaseSubsidyAllocation)
        .options(selectinload(PurchaseSubsidyAllocation.subsidy))
        .where(PurchaseSubsidyAllocation.purchase_id == pid)
    )
    allocations = alloc_r.scalars().all()
    single_ru_map: dict = {}
    if p.reimbursement_user_id and p.reimbursement_user:
        single_ru_map = {p.reimbursement_user_id: p.reimbursement_user.full_name}
    single_su_map: dict = {}
    if p.stopped_by and p.stopped_by_user:
        single_su_map = {p.stopped_by: (p.stopped_by_user.full_name or p.stopped_by_user.username)}
    single_tz_waived_by_map: dict = {}
    if p.tz_waived_by_user_id and p.tz_waived_by_user:
        single_tz_waived_by_map = {
            p.tz_waived_by_user_id: (p.tz_waived_by_user.full_name or p.tz_waived_by_user.username)
        }
    # Владелец (30.09): фолбэк «Контрагент» авансового — см. sn_map в
    # list_purchases выше, тот же источник (Purchase.service_note_by).
    single_sn_map: dict = {}
    if p.service_note_by and p.service_note_author:
        single_sn_map = {
            p.service_note_by: (p.service_note_author.full_name or p.service_note_author.username)
        }

    # Перф (2026-09-27, жалоба «закупка грузится 10 сек», rt=2.2с на
    # GET /purchases/{id}): compute_feo_plan_tree — тяжёлый агрегат по ВСЕЙ
    # субсидии (план/факт/превышение каждой категории дерева ФЭО), а не по
    # одной закупке. Раньше карточка считала его ДВАЖДЫ за один запрос —
    # внутри _compute_purchase_feo_excess и ещё раз ниже для _item_plan_map.
    # Считаем один раз здесь и передаём готовое дерево в оба места (ПРАВИЛО
    # №6 — одна и та же формула, один вызов на запрос; список
    # ?with_feo_excess=true не трогаем, там свой единственный вызов на batch).
    _plan_tree_single: dict = await compute_feo_plan_tree(db, [p.subsidy_id]) if p.subsidy_id else {}

    # Превышение плана ФЭО (план crystalline-soaring-heron.md, п.4) — раньше
    # считалось только в списке (?with_feo_excess=true), карточка отдавала пусто.
    # Общий код с list_purchases — см. _compute_purchase_feo_excess.
    _single_feo_excess_map = await _compute_purchase_feo_excess(db, [p], tree=_plan_tree_single)

    # Значок «Стоит: план субсидии выше ФЭО на X» (владелец, 19.10.2026) —
    # то же дерево _plan_tree_single, второй раз не считаем (ПРАВИЛО №6).
    _single_ceiling_map = await compute_purchase_ceiling_block(db, [p], tree=_plan_tree_single)

    # Расхождение категории ФЭО между шапкой/позицией/плановой позицией
    # (владелец, 2026-09-02) — см. _compute_purchase_feo_mismatch, тот же код
    # для списка и карточки.
    _single_feo_mismatch_map = await _compute_purchase_feo_mismatch(db, [p])

    # Остаток плановой позиции на КАЖДУЮ строку закупки (план п.4, «по позициям
    # отдавать остаток их плановой позиции, чтобы строку можно было подсветить»):
    #   - позиция привязана к FeoPlannedItem (Ур.5) — остаток берём с точностью
    #     до позиции (planned_item_consumption — тот же расчёт, что и в
    #     /feo-planned-items/residuals, БЕЗ exclude — это read-only карточка
    #     закупки, а не форма редактирования, своя же строка обязана входить в
    #     «съедено», иначе остаток был бы неправдой);
    #   - позиция только с feo_category_id (без Ур.5, план листа целиком) —
    #     остаток узла дерева ФЭО (compute_feo_plan_tree.residual), тот же расчёт,
    #     что использует /feo-categories/plan-positions для строк kind='feo_article'.
    _item_plan_map: dict = {}
    if p.items and p.subsidy_id:
        from app.models.feo_planned_item import FeoPlannedItem
        _fpi_ids = list({it.feo_planned_item_id for it in p.items if it.feo_planned_item_id})
        _fpi_residual: dict = {}
        if _fpi_ids:
            from app.services.feo_plan import planned_item_consumption as _planned_item_consumption
            _fpi_rows = (await db.execute(
                select(FeoPlannedItem.id, FeoPlannedItem.amount).where(FeoPlannedItem.id.in_(_fpi_ids))
            )).all()
            _fpi_amounts = {r[0]: float(r[1] or 0) for r in _fpi_rows}
            _fpi_cons = await _planned_item_consumption(db, _fpi_ids)
            for _fid in _fpi_ids:
                _amt = _fpi_amounts.get(_fid, 0.0)
                _used = (_fpi_cons.get(_fid) or {}).get("used", 0.0)
                _fpi_residual[_fid] = (_amt - _used, _amt)
        # Перф: дерево уже посчитано один раз выше (_plan_tree_single) для
        # _compute_purchase_feo_excess — второй вызов compute_feo_plan_tree
        # тут не нужен, переиспользуем тот же dict (ПРАВИЛО №6).
        _tree = _plan_tree_single
        for it in p.items:
            if it.feo_planned_item_id and it.feo_planned_item_id in _fpi_residual:
                _item_plan_map[it.id] = _fpi_residual[it.feo_planned_item_id]
                continue
            _cid = it.feo_category_id or p.feo_category_id
            _node = _tree.get(_cid) if _cid else None
            if _node is not None:
                _item_plan_map[it.id] = (_node.get("residual"), _node.get("plan"))

    _wish_title_map: dict = {}
    _wish_status_map: dict = {}
    if p.wish_id:
        from app.models.wish import Wish as _Wish
        _w = await db.get(_Wish, p.wish_id)
        if _w:
            _wish_title_map[p.wish_id] = _w.title
            _wish_status_map[p.wish_id] = _w.status

    # ПРАВИЛО №6 (2026-09-05): единый расчёт суммы закупки — одна закупка,
    # load_purchase_amounts(db, [p.id]) переиспользует ту же bulk-функцию, что
    # и список (без второй формулы для detail-view).
    from app.services.purchase_amounts import load_purchase_amounts as _load_purchase_amounts_single
    _single_amounts_map = await _load_purchase_amounts_single(db, [p.id])
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` —
    # расчёт, не колонка БД (app.services.purchase_economy, ПРАВИЛО №6).
    from app.services.purchase_economy import purchase_economy_bulk as _purchase_economy_bulk_single
    _single_economy_map = await _purchase_economy_bulk_single(db, [p.id])

    _receipt_file_meta_map: dict = {}
    if p.files:
        from app.services.purchase_file_receipts import load_receipt_meta_for_purchase
        _receipt_file_meta_map = await load_receipt_meta_for_purchase(db, p.id, p.files, purchase=p)

    from app.services.article_mismatch_check import build_purchase_statement_mismatches as _build_stmt_mismatches
    _single_statement_mismatch_map = await _build_stmt_mismatches(db, [p])

    out = _purchase_to_full(
        p, contractors, subsidies, allocations=allocations, contractor_inns=contractor_inns_single,
        ru_map=single_ru_map, su_map=single_su_map,
        feo_excess_map=_single_feo_excess_map, item_plan_map=_item_plan_map, wish_title_map=_wish_title_map,
        wish_status_map=_wish_status_map, feo_mismatch_map=_single_feo_mismatch_map,
        amounts_map=_single_amounts_map, contract=p.contract,
        tz_waived_by_map=single_tz_waived_by_map, sn_map=single_sn_map,
        ceiling_map=_single_ceiling_map,
        subsidy_sandbox_map=subsidy_sandbox_map_single,
        economy_map=_single_economy_map,
        receipt_file_meta_map=_receipt_file_meta_map,
        statement_article_mismatch_map=_single_statement_mismatch_map,
    )
    # phase26-m: populate framework_contract_total for single purchase view
    if p.contract_id and p.purchase_contract_type in ('framework_cumulative', 'framework_with_amount'):
        c = p.contract
        if c:
            if c.max_amount is not None:
                out.framework_contract_total = c.max_amount
            else:
                from app.services.purchase_amounts import effective_amount_expr as _eff_expr_single
                sum_r = await db.execute(
                    select(func.coalesce(func.sum(_eff_expr_single()), Decimal("0"))).where(Purchase.contract_id == p.contract_id)
                )
                out.framework_contract_total = sum_r.scalar() or Decimal("0")

    # Phase 31: unseen_fields for single purchase GET (D-05..D-09)
    try:
        from app.routers.entity_changes import get_unseen_map as _get_unseen_map
        _unseen_single = await _get_unseen_map(db, 'purchase', [pid], current_user.id)
        _unseen_fields = _unseen_single.get(pid, [])
        out.unseen_fields = _unseen_fields
        out.unseen_changes_count = len(_unseen_fields)
    except Exception as _exc:
        import logging as _log
        _log.getLogger(__name__).warning("unseen purchase single failed: %s", _exc)

    # Phase 31-04: contract_conflict — single GET (p.contract уже загружен selectinload'ом выше, без доп. запроса)
    if p.contract_id:
        _c = p.contract
        if _c:
            out.contract_conflict = (
                (_c.number is not None and p.contract_number != _c.number)
                or (_c.date is not None and p.contract_date != _c.date)
            )

    return out


@router.post("/", response_model=PurchaseOut)
async def create_purchase(
    data: PurchaseCreate,
    admin_override: bool = Query(False),
    context: str = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user)
):
    if admin_override and current_user.role not in ADMIN_ROLES:
        raise HTTPException(403, "Обход бюджетного ограничения доступен только администратору")

    is_advance = (data.purchase_method == 'advance')
    is_sn = (context == 'service_note_delivery')
    if not is_advance and not is_sn:
        raise HTTPException(
            403,
            detail="Прямое создание закупки отключено. Создайте заявку в разделе «Заявки на закупку» и отправьте на согласование — после одобрения она автоматически станет закупкой в «Плане закупок». Исключения: авансовые отчёты и СЗ на выдачу."
        )

    from app.services.subsidy_draft_guard import assert_subsidy_approved_for_binding
    await assert_subsidy_approved_for_binding(db, data.subsidy_id)
    for _alloc in (data.subsidy_allocations or []):
        await assert_subsidy_approved_for_binding(db, _alloc.subsidy_id)

    # ИСПРАВЛЕНИЕ С1 (19.10.2026): assert_subsidy_approved_for_binding проверяет
    # только СТАТУС субсидии (draft/approved), не доступ конкретного
    # пользователя — отозванный per-subsidy грант (UserSubsidyAccess) не мешал
    # завести закупку в субсидии, к которой доступ явно отозван. Тот же
    # источник видимости, что у списка закупок (routers/purchases.py::
    # list_purchases, scope purchases/advance_reports/service_notes).
    if data.subsidy_id is not None:
        from app.auth.visibility import get_visible_subsidy_ids
        from app.models.user_subsidy_access import UserSubsidyAccess
        _scope = "advance_reports" if is_advance else ("service_notes" if is_sn else "purchases")
        _vis_subs = await get_visible_subsidy_ids(current_user, db, _scope)
        if _vis_subs is not None and data.subsidy_id not in _vis_subs:
            _granted = (await db.execute(
                select(UserSubsidyAccess.id).where(
                    UserSubsidyAccess.user_id == current_user.id,
                    UserSubsidyAccess.subsidy_id == data.subsidy_id,
                )
            )).scalar_one_or_none()
            if _granted is None:
                raise HTTPException(404, "Субсидия не найдена")

    items_data = data.items or []

    # Правило владельца (22.10.2026, заявка №209): товары/услуги/работы
    # нельзя ставить в статью ФОТ — ЕДИНСТВЕННАЯ проверка (ПРАВИЛО №6), см.
    # app.services.payroll_category_guard. Эффективная категория позиции —
    # ТОТ ЖЕ резолвер, что и у заявок (effective_item_feo_category_id,
    # app.services.feo_effective_category) — при feo_per_item=False («одна
    # категория на всю закупку») собственная feo_category_id позиции
    # (протухший остаток) не учитывается, всегда категория шапки.
    from app.services.feo_effective_category import effective_item_feo_category_id
    from app.services.payroll_category_guard import assert_no_goods_in_payroll
    _payroll_items_by_cat: dict[int, list] = {}
    for _pi in items_data:
        _pcid = effective_item_feo_category_id(
            bool(data.feo_per_item), data.feo_category_id, _pi.feo_category_id,
        )
        if _pcid:
            _payroll_items_by_cat.setdefault(_pcid, []).append(_pi)
    for _pcid, _pitems in _payroll_items_by_cat.items():
        await assert_no_goods_in_payroll(db, _pcid, _pitems)

    # Авансовый (владелец, 30.09.2026, решение повторное и жёсткое): каждая
    # позиция без явной привязки к плану получает СОБСТВЕННУЮ auto-plan
    # позицию, БЕЗ матчинга по имени (см. app/services/advance_auto_plan.py —
    # «эта закупка не была в плане, не сопоставляем»). Мутирует items_data
    # (ещё pydantic) ДО пересчёта сумм/проверок ниже — те уже обязаны видеть
    # актуальный feo_planned_item_id, тот же порядок, что и в update_purchase
    # (см. вызов auto_assign_planned_items там).
    if is_advance:
        from app.services.advance_auto_plan import sync_advance_auto_plan_items
        await sync_advance_auto_plan_items(
            items_data, data.feo_category_id, db,
            note="авансовым отчётом (создание)",
            per_item_mode=bool(data.feo_per_item),
        )

    # Compute total_nmck from items.
    # ПРАВИЛО №6 (волна 4b-2d): было `sum(...) or data.nmck` — до вставки в БД
    # это единственный расчёт «плановой суммы» (recalc_purchase_money ниже,
    # после db.flush(), пересчитает то же самое из уже сохранённых
    # PurchaseItem — не вторая копия формулы, а её же предварительный
    # предпросмотр для бюджетной проверки/проверки превышения ФЭО ДО записи).
    # Python-truthy `or` путал легитимный 0 (позиции есть, их сумма ровно 0) с
    # «позиций нет» — тогда total_nmck ошибочно подменялся на data.nmck.
    _items_sum_create = sum((i.total_price or Decimal("0")) for i in items_data) if items_data else None
    total_nmck = _items_sum_create if _items_sum_create is not None else data.nmck

    # Задача владельца (2026-08-05) «блокировать пока не согласовано превышение плана
    # ФЭО»: создание закупки — увеличивающее план действие. Проверяем по КАЖДОЙ
    # категории ФЭО, к которой отнесены позиции (per-item feo_category_id,
    # fallback — категория закупки целиком).
    # Владелец (2026-09-03): «перекос ветки — предупреждение, не блокировка» —
    # assert_no_unapproved_excess больше не бросает 409 за перекос ОТДЕЛЬНОЙ
    # категории (excess_amount), возвращает список предупреждений вместо этого
    # (см. её docstring в feo_plan.py). Собираем их сюда для немедленного
    # ответа (excess_warnings в PurchaseOut) — тот же паттерн, что уже применён
    # в app.routers.wishes._collect_excess_warnings.
    _excess_warnings: list[dict] = []
    # Задача владельца (план ancient-prancing-music.md, раздел E, 2026-09-21):
    # превышение ПО ТИПУ (товары/услуги) — собрано ниже (в блоке assert_no_
    # unapproved_excess, где уже известны затронутые категории), регистрируется
    # ПОСЛЕ создания закупки (см. context_label с purchase_number ниже).
    _type_violations: list[dict] = []

    if not admin_override and data.purchase_basis != 'service_note':
        _budget_check_amount = total_nmck if total_nmck is not None else data.planned_total_price
        # Авансовый отчёт (is_advance) — черновик, обязан сохраняться всегда (задача
        # владельца 2026-09-16, п.3): превышение бюджета здесь только предупреждает
        # (excess_warnings), полная блокирующая проверка — на «Отправить на
        # согласование» (не здесь, ПРАВИЛО №6 — не заводим второй расчёт превышения).
        _budget_warning = await _check_budget(
            data.subsidy_id, _budget_check_amount, None, db,
            raise_on_exceed=not is_advance,
        )
        if _budget_warning:
            _excess_warnings.append(_budget_warning)

    if not admin_override:
        _cat_amounts: dict[int, Decimal] = {}
        _cat_unplanned_amounts: dict[int, Decimal] = {}
        for _i in items_data:
            _cid = _i.feo_category_id or data.feo_category_id
            if _cid:
                _cat_amounts[_cid] = _cat_amounts.get(_cid, Decimal("0")) + (_i.total_price or Decimal("0"))
                if getattr(_i, "over_plan", False) or getattr(_i, "feo_planned_item_id", None) is None:
                    _cat_unplanned_amounts[_cid] = _cat_unplanned_amounts.get(_cid, Decimal("0")) + (_i.total_price or Decimal("0"))
        if not _cat_amounts and data.feo_category_id:
            _cat_amounts[data.feo_category_id] = total_nmck if total_nmck is not None else Decimal("0")
            _cat_unplanned_amounts[data.feo_category_id] = _cat_amounts[data.feo_category_id]
        for _cid in _cat_amounts:
            _excess_warnings.extend(
                await assert_no_unapproved_excess(db, _cid, adding_amount=_cat_unplanned_amounts.get(_cid, Decimal("0")))
            )
        # Задача владельца (раздел E, 2026-09-21): мягкий контроль превышения
        # ПО ТИПУ — collect здесь (те же затронутые категории, что и выше),
        # register ПОСЛЕ создания закупки (см. ниже, покрывает и уровень
        # субсидии целиком — collect_type_excess_violations проверяет её
        # безусловно, не только переданные категории).
        if data.subsidy_id:
            _type_violations = await collect_type_excess_violations(
                db, data.subsidy_id, list(_cat_amounts.keys()),
            )

    # Шаг 5 «цена ТЗ не выше плановой» (владелец, 2026-08-07): по каждой позиции,
    # ДО создания закупки. over_plan=true пропускаем — такая позиция сознательно
    # сверх плана и уже проходит через assert_no_unapproved_excess выше.
    # Владелец (2026-08-17, прод-инцидент РЕЕ-2026-00887): позиции, привязанные
    # к ОДНОЙ и той же плановой позиции, накапливаются в пределах ЭТОЙ закупки
    # (та же группировка, что у assert_tz_batch_not_over_plan) — иначе две строки
    # в сумме превышают план, каждая проходя поодиночке.
    # Владелец (2026-09-02): больше НЕ 409 здесь — этот путь тоже создаёт закупку
    # автоматически (авансовый отчёт/СЗ, см. is_advance/is_sn выше), симметрично
    # заявке. Собираем нарушения, регистрируем запрос на согласование ПОСЛЕ
    # создания закупки ниже (см. app.services.tz_excess_approval).
    _tz_violations: list[dict] = []
    if not admin_override:
        _tz_violations = await collect_tz_over_plan_violations(
            db, items_data, fallback_category_id=data.feo_category_id,
        )

    # Ядро вставки (генерация номера/реестра, Purchase(**dump), позиции с
    # матчингом товара/контрагента/формы строки, снимок плана, субсидийные
    # аллокации, пересчёт денег, BudgetHistory) вынесено в
    # app/services/purchase_create_core.py::insert_purchase_with_items —
    # ПРАВИЛО №5/№6, рефакторинг 02.10.2026 без изменения поведения. Авто-заявка
    # авансового и регистрация согласований превышения (ниже) — HTTP-специфичные
    # после-эффекты, остаются здесь.
    from app.services.purchase_create_core import insert_purchase_with_items
    p, _created_items = await insert_purchase_with_items(
        db, data, current_user, items_data=items_data, total_nmck=total_nmck,
    )

    # Авансовый без wish_id → авто-заявка на возмещение (source='advance_report', status='draft').
    # Решение владельца (опрос 2026-09-15): раньше уходила status='submitted' сразу
    # ВСЕМ руководителям по иерархии, хотя никто ничего не отправлял (дефект: у
    # Любарец их двое — Лягин и Цыганов увидел себя согласующим). Теперь черновик —
    # сотрудник сам жмёт «Отправить на согласование» (см. AdvanceReimbursementCard.vue
    # → POST /api/wishes/{id}/submit, тот же эндпоинт, что и у обычных заявок).
    if is_advance and not data.wish_id:
        from app.services.advance_companion_wish import create_advance_companion_wish
        # total_nmck здесь уже записан в p.total_nmck (insert_purchase_with_items
        # выше), функция сама берёт estimated_price из purchase.total_nmck —
        # не передаём отдельным параметром (ПРАВИЛО №6, один источник).
        await create_advance_companion_wish(
            db, p, _created_items,
            created_by=current_user.id,
            org_id=get_single_org_id(current_user) or current_user.org_id,
            status='draft',
            creator=current_user,
        )

    # Save subsidy allocations / пересчёт денег / BudgetHistory — внутри
    # insert_purchase_with_items (см. вызов выше), не дублируем.

    # Владелец (2026-09-02): регистрируем запрос(ы) на согласование превышения ТЗ
    # над плановой позицией ПОСЛЕ создания закупки/позиций (собраны выше, до
    # мутаций, см. _tz_violations) — reuse app.services.tz_excess_approval.
    if _tz_violations:
        await register_tz_excess_approvals(
            db, _tz_violations, subsidy_id=data.subsidy_id, current_user=current_user,
            context_label=f"создание закупки №{p.purchase_number or p.id}",
        )

    # Задача владельца (раздел E, 2026-09-21): регистрируем запрос(ы) на
    # согласование превышения ПО ТИПУ (собраны выше, см. _type_violations) —
    # результат подмешивается в excess_warnings, как и остальные мягкие
    # предупреждения этого эндпоинта (ПРАВИЛО №6 — тот же список, не второй).
    if _type_violations:
        _excess_warnings.extend(await register_type_excess_approvals(
            db, _type_violations, subsidy_id=data.subsidy_id, current_user=current_user,
            context_label=f"создание закупки №{p.purchase_number or p.id}",
        ))

    await db.commit()
    # ПРАВИЛО №6 (группа D5, QA round 2): «голый» `return p` отдавал бы items
    # сырыми колонками (contractor_inn/name = NULL при заданном FK, см.
    # set_item_contractor выше) — фронт получил бы контрагента без имени сразу
    # после сохранения. Тот же _item_to_out, что и GET-эндпоинты (второго
    # сериализатора не заводим), с bulk-картой контрагентов ОДНИМ SELECT на
    # все позиции (без N+1). Простой `db.refresh(p)` НЕ грузит relationships —
    # `item.product`/`p.files` остались бы unloaded, и _item_to_out поймал бы
    # MissingGreenlet при попытке лениво их подгрузить вне greenlet asyncpg
    # (прод-инцидент на закупке 856) — перезагружаем `p` через ЕДИНЫЙ загрузчик
    # load_purchase_for_out (тот же, что GET/PUT), а не голый refresh.
    p = await load_purchase_for_out(db, p.id)
    base = PurchaseOut.model_validate(p).model_dump()
    base["items"] = [io.model_dump() for io in await items_out_with_contractor_map(db, p.items)]
    if _excess_warnings:
        base["excess_warnings"] = _excess_warnings
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` — расчёт
    # (app.services.purchase_economy), не голая колонка БД (та больше не пишется).
    from app.services.purchase_economy import purchase_economy_bulk as _economy_bulk_create
    _econ_bucket_create = (await _economy_bulk_create(db, [p.id])).get(p.id)
    base["economy"] = _econ_bucket_create["economy"] if _econ_bucket_create else None
    base["economy_no_planned_price_items"] = _econ_bucket_create["unmeasured_total"] if _econ_bucket_create else 0
    base["economy_unmeasured_by_reason"] = dict(_econ_bucket_create["unmeasured_by_reason"]) if _econ_bucket_create else None
    return base


@router.put("/{pid}")
async def update_purchase(
    pid: int,
    data: PurchaseCreate,
    admin_override: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user)
):
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): _has_purchase_write_access по дизайну
    # полагается на то, что «кто смог прочесть (GET /{pid}), тот может и
    # сохранить» — но до этой правки GET /{pid} сам не проверял видимость,
    # поэтому PATCH/PUT тоже были открыты. Теперь GET гейтится через
    # object_visibility.ensure_purchase_visible — PUT/PATCH обязаны пройти
    # ТОТ ЖЕ гейт, а не полагаться на устаревшее предположение комментария.
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    result = await db.execute(select(Purchase).where(Purchase.id == pid))
    p = result.scalar_one_or_none()
    if not p:
        raise HTTPException(404, "Not found")
    old_planned_total_price = p.planned_total_price  # capture BEFORE setattr loop
    # Владелец 09.11.2026, ложный 409 на закупке 4882: снимок потолка субсидии
    # ДО изменений (при смене субсидии в PUT смотрим на новую субсидию).
    _target_subsidy_id = data.subsidy_id if getattr(data, "subsidy_id", None) is not None else p.subsidy_id
    _ceiling_before: dict | None = None
    if _target_subsidy_id and not admin_override:
        from app.services.subsidy_ceiling import ceiling_snapshot
        _ceiling_before = await ceiling_snapshot(db, _target_subsidy_id)

    # Задача владельца, план zany-fluttering-mountain.md п.4 (2026-08-10): PUT
    # заменяет ВСЕ позиции закупки (delete+recreate ниже), у каждой может быть
    # СВОЯ feo_category_id, отличная от p.feo_category_id. Старая проверка ниже
    # смотрела только на p.feo_category_id целиком — если позиции распределены
    # по нескольким категориям (feo_per_item), рост суммы в ОДНОЙ из них проходил
    # мимо гейта, пока «нетто» по закупке не рос. Снимок «сколько СЕЙЧАС числится
    # по каждой категории» — ДО удаления старых позиций — нужен для сравнения.
    old_item_cat_amounts: dict[int, Decimal] = {}
    old_item_unplanned_cat_amounts: dict[int, Decimal] = {}
    for _oi in p.items:
        _ocid = _oi.feo_category_id or p.feo_category_id
        if _ocid:
            old_item_cat_amounts[_ocid] = old_item_cat_amounts.get(_ocid, Decimal("0")) + Decimal(str(_oi.total_price or 0))
            if getattr(_oi, "over_plan", False) or getattr(_oi, "feo_planned_item_id", None) is None:
                old_item_unplanned_cat_amounts[_ocid] = old_item_unplanned_cat_amounts.get(_ocid, Decimal("0")) + Decimal(str(_oi.total_price or 0))
    # Владелец (30.09.2026 — авансовый; расширено 14.10.2026, задача 3, «уборка
    # фантомов в ЛЮБОЙ закупке»): PUT удаляет и пересоздаёт ВСЕ PurchaseItem
    # (см. delete(PurchaseItem) ниже) — снимок плановых позиций, на которые
    # ссылались СТАРЫЕ строки, нужен ДО удаления, чтобы после пересоздания
    # деактивировать (см. plan_autoassign.deactivate_if_orphaned) те, что
    # больше никем не используются — позиция ушла из закупки (любой, не
    # только авансовой), её авто-плановая позиция не должна оставаться в
    # плане призраком (см. app/services/advance_auto_plan.py — для авансовых,
    # и обычное auto_assign_planned_items/move_or_detach_planned_item — для
    # остальных).
    _old_advance_fpi_ids: set[int] = {i.feo_planned_item_id for i in p.items if i.feo_planned_item_id is not None}
    _old_linked_receipt_ids: set[int] = {i.receipt_id for i in p.items if getattr(i, "receipt_id", None) is not None}
    # Phase 31: capture old values for diff-tracking BEFORE any mutation
    _old_purchase_values = {f: getattr(p, f, None) for f in PURCHASE_TRACKED_FIELDS}
    # Employees/managers can save any purchase they have access to (org-level access checked at list level)
    if not await _has_purchase_write_access(current_user, db):
        raise HTTPException(403, "Нет прав на редактирование этой закупки. Обратитесь к администратору организации.")
    if admin_override and current_user.role not in ADMIN_ROLES:
        raise HTTPException(403, "Обход бюджетного ограничения доступен только администратору")

    from app.services.subsidy_draft_guard import assert_subsidy_approved_for_binding
    await assert_subsidy_approved_for_binding(db, data.subsidy_id)
    for _alloc in (data.subsidy_allocations or []):
        await assert_subsidy_approved_for_binding(db, _alloc.subsidy_id)

    items_data = data.items or []
    _is_adv_for_zero = (
        data.purchase_method == "advance"
        or getattr(p, "purchase_method", None) == "advance"
    )
    _zeroed_receipt_ids: set[int] = set()
    if _is_adv_for_zero and items_data:
        from app.services.receipt_sync import zeroed_receipt_ids_from_items
        _zeroed_receipt_ids = zeroed_receipt_ids_from_items(items_data)
        if _zeroed_receipt_ids:
            items_data = [
                it for it in items_data
                if getattr(it, "receipt_id", None) not in _zeroed_receipt_ids
            ]

    # Владелец (2026-09-20, добивка): PUT заменяет ВСЕ позиции закупки —
    # тот же замок «категория позиции берётся из плана», что и в точечном
    # PATCH одной позиции (см. app.routers.purchase_items_edit.
    # _guard_item_feo_category_locked_from_plan), но проверяется здесь через
    # СОБСТВЕННУЮ категорию плановой позиции — см. докстринг
    # assert_items_feo_category_matches_planned_items (та же ошибка/код, не
    # вторая копия). Проверяем как можно раньше — до любых мутаций ниже.
    from app.routers.purchase_items_edit import assert_items_feo_category_matches_planned_items
    await assert_items_feo_category_matches_planned_items(items_data, db)

    if _zeroed_receipt_ids and not items_data:
        items_sum = Decimal("0")
    else:
        items_sum = sum((i.total_price or Decimal("0")) for i in items_data) or data.nmck

    # Phase 28 B4: validate assigned_user_id on PUT
    if data.assigned_user_id is not None and data.assigned_user_id != 0:
        target = await db.get(User, data.assigned_user_id)
        if target is None:
            raise HTTPException(422, f"Пользователь {data.assigned_user_id} не найден")
    elif data.assigned_user_id == 0:
        raise HTTPException(422, "Укажите ответственного исполнителя")

    # Правило владельца (22.10.2026, расширено 28.10.2026 на assigned_user_id):
    # инициатор, адресат служебной записки и ответственный исполнитель —
    # только штат организации субсидии (PUT использует PurchaseCreate — все
    # три поля в схеме, все попадают в generic setattr ниже). Проверяем,
    # только если значение реально меняется (см. docstring
    # assert_service_note_people_in_staff).
    _sn_changes_put = {}
    if data.service_note_by is not None and data.service_note_by != p.service_note_by:
        _sn_changes_put["service_note_by"] = data.service_note_by
    if data.service_note_to_user_id is not None and data.service_note_to_user_id != p.service_note_to_user_id:
        _sn_changes_put["service_note_to_user_id"] = data.service_note_to_user_id
    if data.assigned_user_id is not None and data.assigned_user_id != 0 and data.assigned_user_id != p.assigned_user_id:
        _sn_changes_put["assigned_user_id"] = data.assigned_user_id
    if _sn_changes_put:
        from app.services.service_note_people import assert_service_note_people_in_staff
        await assert_service_note_people_in_staff(db, p, _sn_changes_put)

    # Opportunistic backfill: legacy purchases с assigned_user_id=NULL
    # становятся видимыми создателю через первое же сохранение.
    if p.assigned_user_id is None and not getattr(data, "assigned_user_id", None):
        p.assigned_user_id = current_user.id

    # Auto-assign purchase_number if missing
    if not p.purchase_number:
        max_result = await db.execute(select(func.coalesce(func.max(Purchase.purchase_number), 0)))
        p.purchase_number = max_result.scalar() + 1

    # НМЦК logic: frozen after "contracted" status.
    # ПРАВИЛО №6 (2026-09-05): эта переменная (и статус, по которому она
    # считается — ДО setattr-цикла ниже, т.е. ещё старый p.status) теперь
    # используется ТОЛЬКО (a) для setattr-гейта payload'а ("не дать клиенту
    # перезаписать замороженный total_nmck/planned_total_price напрямую из
    # тела запроса", см. цикл ниже) и (b) для суммы бюджетной проверки здесь
    # (p.total_nmck ещё хранит значение из БД — сам пересчёт полей делает
    # ЕДИНСТВЕННЫЙ писатель денежных колонок, recalc_purchase_money, вызванный
    # ниже ПОСЛЕ setattr-цикла — там уже актуальный, новый статус этого PUT).
    # Раньше этот блок сам писал total_nmck/planned_total_price = items_sum —
    # второй писатель наряду с recalc_purchase_money, устранён здесь.
    CONTRACTED_STATUSES = ("contracted", "ordered", "delivered", "paid")
    is_contracted = p.status in CONTRACTED_STATUSES
    # Локальная (не персистентная) величина для двух проверок ниже — ТОЧНО та
    # же формула, что раньше физически записывалась в p.total_nmck на этом
    # месте; здесь она больше НЕ пишется в модель (это и есть устранённый
    # второй писатель), только используется как значение для гейтов.
    _total_nmck_for_checks = p.total_nmck if is_contracted else items_sum

    # Владелец (2026-09-03): «перекос ветки — предупреждение, не блокировка» —
    # копится за весь PUT (см. обе точки extend ниже) и отдаётся в ответе как
    # excess_warnings. Объявлено здесь (раньше по коду, чем раньше), чтобы
    # бюджетная проверка ниже тоже могла класть сюда предупреждение вместо 422
    # для авансового отчёта (см. _is_advance_update, п.3 задачи 2026-09-16).
    _excess_warnings: list[dict] = []
    _is_advance_update = (data.purchase_method == 'advance')
    # Задача владельца (раздел E, 2026-09-21): превышение ПО ТИПУ — собрано
    # ниже (там, где уже известны затронутые категории PUT'а), регистрируется
    # ПОСЛЕ сохранения позиций (см. _tz_violations_put — та же схема).
    _type_violations_put: list[dict] = []

    if not admin_override and data.purchase_basis != 'service_note':
        budget_amount = _total_nmck_for_checks
        # 12-02: per-item FEO budget check
        _feo_check_items = [
            {"feo_planned_item_id": i.feo_planned_item_id, "amount": i.total_price}
            for i in items_data
            if i.feo_planned_item_id and i.total_price
        ]
        # Авансовый отчёт — черновик, обязан сохраняться всегда (задача владельца
        # 2026-09-16, п.3): субсидийный бюджет здесь только предупреждает.
        # FEO-item-level check (feo_items) НЕ смягчается — намеренно жёсткий
        # контроль «ТЗ над плановой позицией» без обходов (ПРАВИЛО №6 в CLAUDE.md).
        _budget_warning = await _check_budget(
            data.subsidy_id,
            budget_amount or data.planned_total_price,
            pid,
            db,
            feo_items=_feo_check_items,
            is_admin=current_user.role in ADMIN_ROLES,
            raise_on_exceed=not _is_advance_update,
        )
        if _budget_warning:
            _excess_warnings.append(_budget_warning)

    # If contract_id or type changed, reset seq so it gets re-assigned
    old_contract_id = p.contract_id
    old_type = p.purchase_contract_type
    payload_dict = data.model_dump(exclude={"items", "subsidy_allocations"}, exclude_unset=True)
    # ПРАВИЛО №6 (2026-09-07, группа D4): acceptance_doc_name/date/number/
    # amount — производный кэш JSONB acceptance_docs, пишет его ТОЛЬКО
    # app.services.acceptance_docs.sync_scalars (вызывается из replace_docs()
    # ниже) — прямая правка этих 4 полей через payload запрещена, значения
    # из payload игнорируются (схема их всё ещё принимает для обратной
    # совместимости старых клиентов/скриптов).
    for _legacy_key in ("acceptance_doc_name", "acceptance_doc_date", "acceptance_doc_number", "acceptance_doc_amount"):
        payload_dict.pop(_legacy_key, None)
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): Purchase.economy
    # больше не пишется из payload — экономия теперь РАСЧЁТ
    # (app.services.purchase_economy, ПРАВИЛО №6). Поле оставлено в схеме для
    # обратной совместимости старых клиентов, значение молча игнорируется.
    payload_dict.pop("economy", None)

    # ПРАВИЛО №6 (2026-09-07, группа D7): при заданном contract_id (текущем
    # ИЛИ устанавливаемом этим же PUT) шапка договора — contract_number/
    # contract_date/purchase_contract_type/contractor_id — читается ТОЛЬКО из
    # связанного Contract (см. app.services.purchase_contract_header,
    # _sync_purchase_from_contract ниже — единственный писатель этого кэша).
    # Входящие значения из payload молча отбрасываются (без 422 — старые
    # клиенты не ломаем), но перечисляются в ответе contract_fields_ignored.
    _resolved_contract_id_put = payload_dict.get('contract_id', p.contract_id)
    _linked_contract_put = await db.get(Contract, _resolved_contract_id_put) if _resolved_contract_id_put else None
    _contract_fields_ignored: list[str] = []
    if _resolved_contract_id_put and is_framework_contract(_linked_contract_put):
        for _f in CONTRACT_HEADER_FIELDS:
            if _f in payload_dict:
                payload_dict.pop(_f)
                _contract_fields_ignored.append(_f)
        if _linked_contract_put and _linked_contract_put.end_date is not None and "contract_end_date" in payload_dict:
            payload_dict.pop("contract_end_date")
            _contract_fields_ignored.append("contract_end_date")

    # Phase 27.1.4: race-defence — если payload приходит с contractor_id=None,
    # а в БД он был установлен И contract_id не меняется → игнорируем stale null.
    # Это защищает от race в editFrameworkSeq: форма шлёт PUT до завершения async fetch контрагента.
    if (
        'contractor_id' in payload_dict
        and payload_dict['contractor_id'] is None
        and p.contractor_id is not None
        and payload_dict.get('contract_id', p.contract_id) == p.contract_id
    ):
        payload_dict.pop('contractor_id')

    # Владелец (2026-09-01): категория ФЭО после согласования — см.
    # _guard_feo_category_change_after_approval.
    _old_feo_category_id_put = p.feo_category_id
    if "feo_category_id" in payload_dict:
        await _guard_feo_category_change_after_approval(
            p, payload_dict["feo_category_id"], current_user, db
        )

    for k, v in payload_dict.items():
        # Don't overwrite frozen total_nmck
        if is_contracted and k in ("total_nmck", "planned_total_price"):
            continue
        # ПРАВИЛО №6: acceptance_docs — единственный писатель app.services.
        # acceptance_docs.replace_docs (dedup + flag_modified), не голый setattr.
        if k == "acceptance_docs":
            continue
        setattr(p, k, v)
    if "acceptance_docs" in payload_dict:
        _acc_docs.replace_docs(p, payload_dict["acceptance_docs"])

    if _linked_contract_put and not is_framework_contract(_linked_contract_put):
        if p.contract_number and not p.contract_number.startswith("ВРЕМ-"):
            p.contract_number_is_temporary = False
        sync_single_contract_from_purchase(p, _linked_contract_put)

    # Правило владельца (22.10.2026, заявка №209): товары/услуги/работы
    # нельзя ставить в статью ФОТ (ПРАВИЛО №6, одна проверка — см.
    # app.services.payroll_category_guard) — p.feo_category_id/feo_per_item
    # уже финальные (setattr выше применил payload), items_data — новый
    # состав позиций PUT. Эффективная категория — тот же резолвер, что и в
    # create_purchase (effective_item_feo_category_id), не второй способ.
    from app.services.feo_effective_category import effective_item_feo_category_id
    from app.services.payroll_category_guard import assert_no_goods_in_payroll
    _payroll_items_by_cat_put: dict[int, list] = {}
    for _pi in items_data:
        _pcid = effective_item_feo_category_id(
            bool(p.feo_per_item), p.feo_category_id, _pi.feo_category_id,
        )
        if _pcid:
            _payroll_items_by_cat_put.setdefault(_pcid, []).append(_pi)
    for _pcid, _pitems in _payroll_items_by_cat_put.items():
        await assert_no_goods_in_payroll(db, _pcid, _pitems)

    # Владелец (2026-08-12, «закупка сама становится планом»): PUT — единственный
    # путь добавить/поменять позицию в УЖЕ СУЩЕСТВУЮЩЕЙ закупке напрямую (в обход
    # заявки — реальный случай с прода: категория 3716 «Приобретение брендированных
    # футболок» получила закупку на 149 282,50 ₽ без единой плановой позиции, ФЭО
    # автозаведения тогда не видело). Каждая позиция с категорией ФЭО (своей или
    # закупки целиком, items_data уже несёт её из payload'а — категория «применена»
    # раньше любых расчётных проверок ниже) без явной привязки находит/заводит
    # FeoPlannedItem — ДО assert_no_unapproved_excess/assert_tz_not_over_plan ниже,
    # иначе им не с чем сравнивать (тот же порядок, что в wishes.py._distribute_
    # wish_to_purchases). Работает на items_data (ещё pydantic, не персистентные
    # PurchaseItem) — auto_assign_planned_items требует только атрибуты
    # item_name/quantity/unit/total_price/feo_category_id/feo_planned_item_id/
    # over_plan, которые есть у обеих сторон; итоговый feo_planned_item_id/
    # over_plan, проставленные функцией на items_data, попадают в PurchaseItem
    # ниже через item_d.model_dump().
    #
    # Авансовый (владелец, 30.09.2026, решение повторное и жёсткое): «не
    # сопоставляем» — здесь НЕ дедуп по имени auto_assign_planned_items, а
    # sync_advance_auto_plan_items (app/services/advance_auto_plan.py): каждая
    # позиция без своей плановой получает СОБСТВЕННУЮ новую, а уже привязанная
    # к СВОЕЙ авто-плановой синхронизирует туда изменившиеся кол-во/цену.
    if _is_advance_update:
        from app.services.advance_auto_plan import sync_advance_auto_plan_items
        await sync_advance_auto_plan_items(
            items_data, p.feo_category_id, db,
            note=f"авансовым отчётом №{p.purchase_number or p.id} (правка)",
            per_item_mode=bool(p.feo_per_item),
        )
    elif p.status != "wishes":
        await auto_assign_planned_items(
            items_data, p.feo_category_id, db,
            note=f"закупкой №{p.purchase_number or p.id} (правка вне заявки)",
            per_item_mode=bool(p.feo_per_item),
        )

    # Задача владельца (2026-08-05) «блокировать пока не согласовано превышение плана
    # ФЭО», расширено 2026-08-10 (план zany-fluttering-mountain.md п.4) на ПЕР-ITEM
    # категории: изменение закупки, увеличивающее сумму В КОНКРЕТНОЙ категории ФЭО
    # (не только на уровне закупки целиком) — УВЕЛИЧИВАЮЩЕЕ план действие. Сравниваем
    # НОВЫЙ снимок по категориям (из items_data, только что распределённого PUT'ом,
    # тот же принцип, что и в create_purchase per-item) со СТАРЫМ (old_item_cat_amounts,
    # снят до удаления старых позиций выше) — категория, чья сумма ВЫРОСЛА (в т.ч. с
    # нуля — позиция перевешена в неё из другой категории), проходит гейт с дельтой
    # роста; категории, чья сумма НЕ выросла (уменьшилась/не изменилась), не трогаем —
    # это путь возврата в рамки плана, блокировать нельзя (см. assert_no_unapproved_excess
    # docstring).
    # Владелец (2026-09-03): «перекос ветки — предупреждение, не блокировка» —
    # см. комментарий у create_purchase выше. Копится за весь PUT (обе точки
    # вызова ниже, плюс бюджетная проверка выше) и отдаётся в ответе как
    # excess_warnings. _excess_warnings объявлен раньше по коду (см. выше,
    # у бюджетной проверки) — здесь не переобъявляем (ПРАВИЛО №6, один список).
    if not admin_override:
        _new_item_cat_amounts: dict[int, Decimal] = {}
        _new_item_unplanned_cat_amounts: dict[int, Decimal] = {}
        for _i in items_data:
            _ncid = _i.feo_category_id or p.feo_category_id
            if _ncid:
                _new_item_cat_amounts[_ncid] = _new_item_cat_amounts.get(_ncid, Decimal("0")) + (_i.total_price or Decimal("0"))
                if getattr(_i, "over_plan", False) or getattr(_i, "feo_planned_item_id", None) is None:
                    _new_item_unplanned_cat_amounts[_ncid] = _new_item_unplanned_cat_amounts.get(_ncid, Decimal("0")) + (_i.total_price or Decimal("0"))
        if not _new_item_cat_amounts and p.feo_category_id:
            _new_item_cat_amounts[p.feo_category_id] = Decimal(str(_total_nmck_for_checks or 0))
            _new_item_unplanned_cat_amounts[p.feo_category_id] = _new_item_cat_amounts[p.feo_category_id]
        _touched_cat_ids = set(_new_item_cat_amounts) | set(old_item_cat_amounts)
        for _cid in _touched_cat_ids:
            _new_amt = _new_item_cat_amounts.get(_cid, Decimal("0"))
            _old_amt = old_item_cat_amounts.get(_cid, Decimal("0"))
            if _new_amt > _old_amt:
                _unplanned_delta = max(
                    Decimal("0"),
                    _new_item_unplanned_cat_amounts.get(_cid, Decimal("0")) - old_item_unplanned_cat_amounts.get(_cid, Decimal("0")),
                )
                _excess_warnings.extend(
                    await assert_no_unapproved_excess(db, _cid, adding_amount=_unplanned_delta, check_ceiling=False)
                )
        # Задача владельца (раздел E, 2026-09-21): мягкий контроль превышения
        # ПО ТИПУ — по всем ЗАТРОНУТЫМ категориям этого PUT (тот же набор, что
        # и цикл выше), register — после сохранения позиций (см. ниже).
        if p.subsidy_id and _touched_cat_ids:
            _type_violations_put = await collect_type_excess_violations(
                db, p.subsidy_id, list(_touched_cat_ids),
            )

    # Задача владельца «план ≠ факт» (шаг C, сессия 2026-08-06): переход закупки
    # в «Договор» — превентивная точка контроля. С этого момента итог закупки
    # (факт по договорным позициям/КП, см. FACT_PRICED_STATUSES в feo_plan.py)
    # уже мог сложиться дороже плана ещё на «Ведётся работа» — если превышение
    # факт-над-планом не согласовано, подписывать договор нельзя (иначе перерасход
    # закрывают постфактум поиском доп. финансирования — ровно то, что владелец
    # просил предотвратить). Проверяем по каждой категории ФЭО позиций закупки
    # (per-item feo_category_id, fallback — категория закупки целиком), как и
    # в create_purchase выше.
    _old_status_for_gate = _old_purchase_values.get("status")
    if not admin_override and p.status == "contracted" and _old_status_for_gate != "contracted":
        _gate_cat_ids: set[int] = set()
        for _i in items_data:
            _cid = _i.feo_category_id or p.feo_category_id
            if _cid:
                _gate_cat_ids.add(_cid)
        if not _gate_cat_ids and p.feo_category_id:
            _gate_cat_ids.add(p.feo_category_id)
        for _cid in _gate_cat_ids:
            _excess_warnings.extend(await assert_no_unapproved_excess(db, _cid, purchase_id=p.id))
        # Владелец (2026-09-02): тот же момент («Договор» — превентивная точка
        # контроля) обязан видеть и item-level превышение ТЗ над плановой позицией
        # (см. app.services.tz_excess_approval — assert_no_unapproved_excess из
        # feo_plan.py его не видит). Проверяем items_data — то, что РЕАЛЬНО будет
        # сохранено (PUT заменяет все позиции целиком, старый p.items не годится
        # для этой проверки — см. комментарий у assert_tz_batch_not_over_plan ниже).
        await assert_no_pending_tz_excess(db, items_data, fallback_category_id=p.feo_category_id)

    # ПРАВИЛО №6 (2026-09-05): единственный писатель денежных колонок — раньше
    # здесь `contract_price = items_sum` писалось В ЛЮБОМ статусе (даже до
    # договора, до единой строки ContractItem) — второе перо, конкурирующее с
    # Σ contract_items.total (см. _recalc_contract_price_from_contract_items).
    # Тем же вызовом пересчитываются total_nmck/planned_total_price/nmck по
    # АКТУАЛЬНОМУ (уже применённому setattr-циклом выше) статусу — см.
    # purchase_money_writer.py. items_sum выше посчитан с Python-truthy
    # фолбэком на data.nmck (используется для бюджетной проверки, не трогаем
    # его формулу) — сюда передаём чистую Σ purchase_items.total_price.
    from app.services.purchase_money_writer import recalc_purchase_money
    _items_total_put = (
        sum((i.total_price or Decimal("0")) for i in items_data)
        if items_data
        else (Decimal("0") if _is_advance_update else None)
    )
    await recalc_purchase_money(db, p, items_total=_items_total_put, force_plan=_is_advance_update)
    if (p.contract_id != old_contract_id or p.purchase_contract_type != old_type) and data.framework_seq is None:
        p.framework_seq = None  # force re-assignment below
    # phase26-j-1 (fix: hotfix после регрессии): sync только при ИЗМЕНЕНИИ contract_id,
    # иначе ручные правки contract_number перетираются на каждом save (Vue v-model шлёт contract_id всегда).
    if p.contract_id and p.contract_id != old_contract_id:
        await _sync_purchase_from_contract(p, db)
    await _assign_framework_seq(p, db, exclude_id=pid)

    # Шаг 5 «цена ТЗ не выше плановой» (владелец, 2026-08-07): по каждой НОВОЙ позиции,
    # ДО удаления старых (PUT заменяет все позиции целиком — старые снимки плана
    # старых строк тут не помогут, проверяем именно то, что придёт в базу).
    # over_plan=true пропускаем — сознательно сверх плана, см. create_purchase выше.
    # Владелец (2026-08-17, прод-инцидент РЕЕ-2026-00887): накопление по общей
    # плановой позиции в пределах ЭТОЙ закупки (та же группировка, что у
    # assert_tz_batch_not_over_plan).
    # Владелец (2026-09-02): больше НЕ 409 здесь. Причина смены решения именно
    # здесь, а не только в create_purchase/wishes.py: PUT — ЕДИНСТВЕННЫЙ путь
    # сохранить закупку целиком (пересылает ВСЕ позиции при КАЖДОМ сохранении, в
    # т.ч. правку поля, никак не связанного с ТЗ) — оставь здесь жёсткий отказ, и
    # закупка, попавшая в План закупок с превышением ТЗ (заявка/аванс/СЗ выше),
    # стала бы НЕРЕДАКТИРУЕМОЙ вообще (кроме admin_override) до момента, пока
    # кто-то не решит превышение — то есть блокировка «дальше двигаться нельзя»
    # молча расползлась бы и на «сохранить дату доставки», а этого владелец не
    # просил. Собираем нарушения, регистрируем запрос ПОСЛЕ сохранения позиций
    # (см. _tz_violations_put ниже) — реальную блокировку ДВИЖЕНИЯ обеспечивает
    # assert_no_pending_tz_excess (см. выше, у входа в «Договор») и
    # purchase_transitions.py (см. её докстринг).
    _tz_violations_put: list[dict] = []
    if not admin_override:
        _tz_violations_put = await collect_tz_over_plan_violations(
            db, items_data, fallback_category_id=p.feo_category_id,
        )

    # Снимок старых плановых позиций ДО удаления (правка прод-инцидента,
    # сессия 2026-09-01, см. app/services/contract_item_link.py): PUT ниже
    # удаляет ВСЕ PurchaseItem и вставляет их заново под новыми id — это
    # рвёт ContractItem.source_item_id (FK ON DELETE SET NULL). Снимок
    # нужен, чтобы после вставки сопоставить старые/новые id и восстановить
    # связь через relink_contract_items(id_map=...) ниже.
    _removed_receipt_old_pi_ids = {
        it.id for it in p.items
        if getattr(it, "receipt_id", None) in _zeroed_receipt_ids and getattr(it, "id", None) is not None
    }
    _old_items_snapshot = [
        (it.id, it.item_name, it.quantity, it.unit_price)
        for it in sorted(p.items, key=lambda x: x.id)
        if it.id not in _removed_receipt_old_pi_ids
    ]
    # Владелец (14.10.2026): from_plan — НЕ патчится с фронта (ПРАВИЛО памяти
    # «новое поле — три места»), PUT восстанавливает его из СТАРОЙ строки по
    # той же карте id_map, что уже чинит ContractItem.source_item_id ниже
    # (build_purchase_item_id_map, ПРАВИЛО №6 — второй матчер не заводим).
    # Позиции без сопоставления (действительно новые) остаются с дефолтом
    # False, заданным схемой PurchaseItemCreate.
    _old_from_plan_by_id: dict[int, bool] = {it.id: bool(it.from_plan) for it in p.items}
    # Для гейта цены (см. _assert_from_plan_items_price_unchanged ниже) —
    # старая цена той же строки, по тому же id_map.
    _old_price_by_id: dict[int, object] = {it.id: it.unit_price for it in p.items}
    _old_accounting_by_id: dict[int, tuple] = {
        it.id: (
            (getattr(it, "okpd2_code", None) or "").strip() or None,
            (getattr(it, "kosgu_code", None) or "").strip() or None,
            (getattr(it, "debit_account", None) or "").strip() or None,
            bool(getattr(it, "codes_locked_by_user", False)),
        )
        for it in p.items
    }

    # item-forms-accommodation-transport.md: p.contract_form уже обновлён setattr-
    # циклом выше (payload_dict), значит item_form_for_purchase_item(p, item)
    # ниже (по КАЖДОЙ строке) видит НОВУЮ форму — см. комментарий у create_purchase.

    # Replace items (auto-link to catalog via fuzzy match if product_id missing)
    if _removed_receipt_old_pi_ids:
        from app.models.contract_item import ContractItem as _ContractItemDel
        await db.execute(
            delete(_ContractItemDel).where(
                _ContractItemDel.purchase_id == pid,
                _ContractItemDel.source_item_id.in_(_removed_receipt_old_pi_ids),
            )
        )
    await db.execute(delete(PurchaseItem).where(PurchaseItem.purchase_id == pid))
    # ПРАВИЛО №6 (группа D5, QA-находка): см. комментарий у create_purchase —
    # тот же обход set_item_contractor через PurchaseItem(**d) есть и на PUT.
    # Карта контрагентов — один SELECT на ВСЕ позиции запроса (без N+1).
    _item_dumps_put = [item_d.model_dump() for item_d in items_data]
    from app.services.purchase_create_core import sanitize_item_receipt_ids as _sanitize_item_receipt_ids
    await _sanitize_item_receipt_ids(db, _item_dumps_put)
    # Владелец (29.10.2026): единица измерения позиции — приведение к
    # каноничному названию ОКЕИ (units_okei.normalize_unit, ПРАВИЛО №6 — тот
    # же справочник, что у фронта и create_purchase_core.py). Неизвестное
    # написание оставляем как есть.
    from app.services.units_okei import normalize_unit as _normalize_unit_put
    for _d_unit_put in _item_dumps_put:
        if _d_unit_put.get("unit"):
            _d_unit_put["unit"] = _normalize_unit_put(_d_unit_put["unit"]) or _d_unit_put["unit"]
    _item_contractor_ids_put = {d.get("contractor_id") for d in _item_dumps_put if d.get("contractor_id")}
    _item_contractors_map_put: dict = {}
    if _item_contractor_ids_put:
        _ic_rows_put = (await db.execute(select(Contractor).where(Contractor.id.in_(_item_contractor_ids_put)))).scalars().all()
        _item_contractors_map_put = {c.id: c for c in _ic_rows_put}

    # W1 (прод, заявка №88, 2026-09-30): позиции этой закупки в порядке
    # _item_dumps_put/items_data — тот же порядок, в котором ниже (авансовый
    # блок) пересобираются WishItems компаньона, что позволяет восстановить
    # hard link purchase_items.wish_item_id на АКТУАЛЬНЫЕ id обеих сторон (PUT
    # пересоздаёт и purchase_items, и wish_items целиком) — см.
    # app/services/advance_wish_sync.py::apply_wish_item_feo_link_to_purchase_item.
    _created_items_put: list[PurchaseItem] = []
    for d in _item_dumps_put:
        if not d.get("product_id") and d.get("item_name"):
            org_id_for_match = get_single_org_id(current_user) or current_user.org_id
            existing = await find_exact_product(
                db, d["item_name"], org_id=org_id_for_match, include_org_null=False,
            )
            if existing:
                d["product_id"] = existing.id
            else:
                new_prod = Product(
                    name=d["item_name"].strip(),
                    # Баг 2026-10-01 (ПРАВИЛО №6): item_type строки позиции —
                    # это Product.item_kind («товар»/«услуга»/«работа»), а не
                    # product_type («Вид» — свободный текст). Запись в
                    # product_type создавала второй источник типа, из-за
                    # которого /products/match затем отдавал его обратно как
                    # item_type (см. app/routers/products_match.py).
                    item_kind=normalize_item_type(d.get("item_type")) or "товар",
                    # price НЕ пишем (решение владельца 14.10): цена позиции
                    # закупки — это цена ЭТОЙ закупки (purchase_items.unit_price),
                    # в каталог не переносится. См. ПРАВИЛО №6,
                    # app/services/items_import_catalog.py и
                    # app/services/purchase_create_core.py — тот же принцип (это
                    # вторая копия того же блока создания товара "на лету", см.
                    # отчёт по задаче 14.10 — не сведена в одну функцию в рамках
                    # этой правки, чтобы не трогать update_purchase сверх минимума).
                    org_id=org_id_for_match,
                )
                db.add(new_prod)
                await db.flush()
                d["product_id"] = new_prod.id
        _d_contractor_id_put = d.pop("contractor_id", None)
        _d_contractor_inn_put = d.pop("contractor_inn", None)
        _d_contractor_name_put = d.pop("contractor_name", None)
        for _code_k_put in ("okpd2_code", "kosgu_code", "debit_account"):
            if _code_k_put in d and d[_code_k_put] is not None:
                d[_code_k_put] = str(d[_code_k_put]).strip() or None
        item = PurchaseItem(purchase_id=pid, **d)
        _created_items_put.append(item)
        # «Проживание и питание»: форма по строке (item.item_form), см.
        # комментарий в create_purchase выше.
        _row_item_form_put = item_form_for_purchase_item(p, item)
        if _row_item_form_put:
            apply_item_amounts(item, _row_item_form_put)
        # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
        _d_contractor_obj_put = _item_contractors_map_put.get(_d_contractor_id_put) if _d_contractor_id_put else None
        if _d_contractor_obj_put is not None:
            set_item_contractor(item, contractor=_d_contractor_obj_put, inn=_d_contractor_inn_put, name=_d_contractor_name_put)
        elif _d_contractor_id_put:
            set_item_contractor(item, contractor_id=_d_contractor_id_put)
        else:
            set_item_contractor(item, inn=_d_contractor_inn_put, name=_d_contractor_name_put)
        # Снимок плана (Шаг 1 «план ≠ факт»): PUT удаляет и пересоздаёт ВСЕ позиции
        # (нет id для сопоставления со старым снимком), поэтому снимок фиксируем из
        # введённых значений только пока закупка ещё в статусе «План закупок» — так
        # же, как PATCH одной позиции ниже. Для более поздних статусов снимок НЕ
        # восстановить из уже удалённой строки — оставляем NULL, а не подставляем
        # текущую (возможно уже не плановую) цену как будто это план.
        if (
            p.status == "plan_schedule"
            and item.planned_quantity is None and item.planned_unit_price is None and item.planned_total is None
        ):
            item.planned_quantity = item.quantity
            item.planned_unit_price = item.unit_price
            item.planned_total = item.total_price
        db.add(item)

    # Phase 26-Z: при PUT — проставить contractor_id во все позиции без контрагента,
    # если на уровне закупки contractor_id установлен. Идемпотентно.
    if p.contractor_id:
        await db.flush()  # flush чтобы только что созданные items видны в SELECT
        _ctr_put = await db.get(Contractor, p.contractor_id)
        if _ctr_put:
            _null_items_put = (await db.execute(
                select(PurchaseItem).where(PurchaseItem.purchase_id == pid, PurchaseItem.contractor_id.is_(None))
            )).scalars().all()
            for _it in _null_items_put:
                # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
                set_item_contractor(_it, contractor=_ctr_put)

    # 12-02: Auto-match FEO items for purchase items without feo_planned_item_id
    suggested_feo_matches = []
    await db.flush()  # ensure new items are visible
    _flushed_items = (await db.execute(
        select(PurchaseItem).where(PurchaseItem.purchase_id == pid)
    )).scalars().all()

    # Владелец (2026-09-02): смена категории ФЭО шапки закупки — см.
    # _reset_incompatible_item_feo_links. ДО авто-подбора ниже, чтобы только
    # что сброшенные позиции сразу попали в suggested_feo_matches (новый
    # подбор по НОВОЙ категории), а не остались молча указывать на старую.
    _feo_links_reset = await _reset_incompatible_item_feo_links(
        _flushed_items, _old_feo_category_id_put, p.feo_category_id,
        bool(p.feo_per_item), db,
    )

    # Восстановление ContractItem.source_item_id (см. снимок выше и
    # app/services/contract_item_link.py): сопоставляем старые/новые id
    # плановых позиций, затем чиним договорные позиции этой закупки ДО
    # commit — одной транзакцией с самим сохранением закупки.
    _purchase_item_id_map = build_purchase_item_id_map(_old_items_snapshot, _flushed_items)
    _relinked_count = await relink_contract_items(db, pid, id_map=_purchase_item_id_map)
    if _relinked_count:
        import logging as _log
        _log.getLogger(__name__).info(
            "relink_contract_items: восстановлено %d связей source_item_id для закупки #%s (update_purchase)",
            _relinked_count, pid,
        )
    _pruned_receipt_ids_put: list[int] = []
    _receipt_ids_to_prune = _old_linked_receipt_ids | _zeroed_receipt_ids
    if _receipt_ids_to_prune:
        from app.services.receipt_sync import prune_orphaned_receipts_after_items_change
        _pruned_receipt_ids_put = await prune_orphaned_receipts_after_items_change(db, p, _receipt_ids_to_prune)
    # Владелец (14.10.2026): from_plan СТАРОЙ строки побеждает то, что пришло
    # с клиентом (см. _old_from_plan_by_id выше) — тот же id_map, второй
    # матчер не заводим. Несопоставленные (действительно новые) позиции
    # остаются со значением из payload (дефолт False у новых).
    _flushed_by_id = {fi.id: fi for fi in _flushed_items}
    _matched_new_ids_codes: set[int] = set()
    for _old_id, _new_id in _purchase_item_id_map.items():
        if _old_id in _old_from_plan_by_id:
            _new_item_fp = _flushed_by_id.get(_new_id)
            if _new_item_fp is not None:
                _new_item_fp.from_plan = _old_from_plan_by_id[_old_id]
                # Владелец (14.10.2026), решение (в): замок цены у from_plan-
                # позиции действует и на PUT (полную замену позиций), не
                # только на PATCH — одна функция-проверка (ПРАВИЛО №6,
                # app/services/feo_item_lock.py::assert_item_price_not_locked),
                # не копия условия. Сравниваем со СТАРОЙ ценой этой же строки
                # (id_map), не с текущим (уже перезаписанным) unit_price.
                if _old_from_plan_by_id[_old_id]:
                    assert_item_price_not_locked(
                        SimpleNamespace(from_plan=True, unit_price=_old_price_by_id[_old_id]),
                        _new_item_fp.unit_price,
                    )
        if _old_id in _old_accounting_by_id:
            _new_item_ac = _flushed_by_id.get(_new_id)
            if _new_item_ac is not None:
                _matched_new_ids_codes.add(_new_id)
                _o_okpd2, _o_kosgu, _o_debit, _o_locked = _old_accounting_by_id[_old_id]
                _n_okpd2 = (getattr(_new_item_ac, "okpd2_code", None) or "").strip() or None
                _n_kosgu = (getattr(_new_item_ac, "kosgu_code", None) or "").strip() or None
                _n_debit = (getattr(_new_item_ac, "debit_account", None) or "").strip() or None
                if (_n_okpd2, _n_kosgu, _n_debit) != (_o_okpd2, _o_kosgu, _o_debit):
                    _new_item_ac.codes_locked_by_user = True
                else:
                    _new_item_ac.codes_locked_by_user = bool(_new_item_ac.codes_locked_by_user) or _o_locked
    for _fi in _flushed_items:
        if _fi.id not in _matched_new_ids_codes:
            if any(getattr(_fi, _ck, None) for _ck in ("okpd2_code", "kosgu_code", "debit_account")):
                _fi.codes_locked_by_user = True

    for idx, pi in enumerate(_flushed_items):
        if pi.feo_planned_item_id is not None:
            continue  # already linked
        match = await _auto_match_feo_item(
            pi.item_name,
            p.subsidy_id,
            p.feo_category_id,
            db,
        )
        if match:
            suggested_feo_matches.append({
                "item_index": idx,
                "purchase_item_id": pi.id,
                "item_name": pi.item_name,
                "suggested_item_id": match[0],
                "suggested_name": match[1],
                "confidence": match[2],
            })

    # Replace subsidy allocations
    await db.execute(delete(PurchaseSubsidyAllocation).where(PurchaseSubsidyAllocation.purchase_id == pid))
    if data.subsidy_allocations:
        for alloc in data.subsidy_allocations:
            db.add(PurchaseSubsidyAllocation(
                purchase_id=pid,
                subsidy_id=alloc.subsidy_id,
                amount=alloc.amount,
            ))

    # Auto-create/link contract record when contract_number is set
    await ensure_contract_linked(p, db)

    # Budget history write hook
    if p.subsidy_id:
        _old = float(old_planned_total_price or 0)
        _new = float(p.planned_total_price or 0)
        if _old != _new:
            from app.models.budget_history import BudgetHistory as _BH
            db.add(_BH(
                subsidy_id=p.subsidy_id,
                purchase_id=p.id,
                entity_type="purchase",
                old_value=_old,
                new_value=_new,
                changed_by_id=current_user.id,
                changed_by_name=getattr(current_user, 'full_name', None) or current_user.username,
                reason=None,
            ))

    # Авансовый: заявка-компаньон — ЗЕРКАЛО закупки, при ЛЮБОМ её статусе
    # (владелец, 30.09, закупка РЕЕ-2026-00963 / заявка №93 status='converted'):
    # правка цены/состава позиций авансового ПОСЛЕ финального согласования
    # компаньона раньше не долетала до wish_items — компаньон молча хранил
    # старую копию (700 ₽ «Бур по бетону», позиция на 400 000 ₽, которую
    # владелец уже удалил в самой закупке). Источник истины для содержимого —
    # ВСЕГДА purchase_items этой закупки (ПРАВИЛО №6); wish_items компаньона —
    # производная копия, которая обязана пересобираться при каждом сохранении
    # закупки, а не только пока заявка формально не одобрена. Статус-фильтр
    # был унаследован от обычных (не авансовых) заявок, где wish и purchase —
    # разные сущности с раздельным жизненным циклом, и там он оправдан; для
    # авансового компаньона это разные записи ОДНОЙ и той же покупки, и
    # человек эту заявку никогда не правит руками напрямую (её редактирование
    # в UI заблокировано на converted, см. update_wish) — значит затирать
    # тут нечего.
    # contract_form/контрагент по-прежнему только ДОЗАПОЛНЯЮТСЯ (см.
    # sync_wish_contract_and_contractor — трогает лишь пустые поля), так что
    # ручной выбор контрагента/формы договора в заявке всё так же не перетирается.
    if p.purchase_method == 'advance' and p.wish_id:
        from app.models.wish import Wish
        from app.models.wish_item import WishItem as WishItemModel
        from app.services.advance_wish_sync import (
            sync_wish_contract_and_contractor,
            sync_wish_header_from_purchase,
            wish_item_kwargs_from_purchase_item,
        )
        _wish = await db.get(Wish, p.wish_id)
        if _wish and getattr(_wish, 'source', None) == 'advance_report':
            _wish.estimated_price = items_sum or p.planned_total_price
            _wish.justification = p.service_note_text
            from app.services.advance_title import build_advance_wish_title
            _wish.title = await build_advance_wish_title(
                db,
                p,
                amount=_wish.estimated_price,
                number=p.registry_number or p.purchase_number or p.id,
            )
            sync_wish_header_from_purchase(_wish, p)
            # Владелец (жалоба по заявке №88, РЕЕ-2026-00962, 2026-09-30): та же
            # синхронизация contract_form/контрагента, что при создании
            # компаньона (см. app/services/advance_wish_sync.py, ПРАВИЛО №6) —
            # иначе правка формы договора/контрагента на закупке не доезжает
            # до уже существующей заявки-компаньона.
            from app.models.user import User as _User
            _creator = await db.get(_User, _wish.created_by) if _wish.created_by else None
            sync_wish_contract_and_contractor(_wish, p, _creator)
            # Пересобрать WishItems из позиций закупки
            await db.execute(delete(WishItemModel).where(WishItemModel.wish_id == _wish.id))
            _new_wish_items_put: list[WishItemModel] = []
            for item_d in items_data:
                d = item_d.model_dump()
                wi = WishItemModel(
                    wish_id=_wish.id,
                    **wish_item_kwargs_from_purchase_item(d),
                )
                db.add(wi)
                _new_wish_items_put.append(wi)
            # W1: восстановить hard link purchase_item → wish_item на АКТУАЛЬНЫЕ id
            # (см. комментарий у _created_items_put выше и
            # app/services/advance_wish_sync.py) — без него построчная правка ФЭО
            # согласующим в заявке-компаньоне не находит строку закупки (прод,
            # заявка №88, 2026-09-30), а следующий PUT закупки эту рассинхронизацию
            # только закрепил бы.
            await db.flush()  # получить WishItem.id
            for _pi, _wi in zip(_created_items_put, _new_wish_items_put):
                _pi.wish_item_id = _wi.id

    # Владелец (30.09.2026 — авансовый; расширено 14.10.2026, задача 3): позиции,
    # удалённые этим PUT'ом (не попавшие в новый items_data), больше не
    # ссылаются на свои старые плановые позиции (_old_advance_fpi_ids, снят ДО
    # delete(PurchaseItem) выше) — деактивируем осиротевшие (deactivate_if_orphaned
    # сама проверяет auto_created и отсутствие ЛЮБЫХ ссылок, включая только что
    # пересобранные WishItems компаньона выше), иначе они остаются в плане
    # призраками. Раньше — только для авансовых (_is_advance_update); теперь для
    # ЛЮБОЙ закупки (жалоба (б)) — второй механизм уборки не заводим, тот же
    # deactivate_if_orphaned.
    if _old_advance_fpi_ids:
        _new_advance_fpi_ids = {i.feo_planned_item_id for i in _flushed_items if i.feo_planned_item_id is not None}
        _removed_advance_fpi_ids = _old_advance_fpi_ids - _new_advance_fpi_ids
        if _removed_advance_fpi_ids:
            from app.models.feo_planned_item import FeoPlannedItem as _FPICleanup
            from app.services.plan_autoassign import deactivate_if_orphaned
            _cleanup_rows = (await db.execute(
                select(_FPICleanup).where(_FPICleanup.id.in_(_removed_advance_fpi_ids))
            )).scalars().all()
            for _fpi_cleanup in _cleanup_rows:
                await deactivate_if_orphaned(db, _fpi_cleanup)

    # 12-03: Auto-create plan-graph version on status→fact or FEO-linked items
    _old_status = _old_purchase_values.get("status")
    _status_became_fact = (
        p.status in ("delivered", "paid")
        and _old_status not in ("delivered", "paid")
    )
    _has_feo_items = any(i.feo_planned_item_id for i in items_data if i.feo_planned_item_id)
    if p.subsidy_id and (_status_became_fact or _has_feo_items):
        if _status_became_fact:
            _st_label = "Оплачено" if p.status == "paid" else "Поставлено"
            _pgv_note = f"Авто-версия: закупка №{p.purchase_number or p.id} → {_st_label}"
        else:
            _pgv_note = f"Авто-версия при сохранении закупки #{p.purchase_number or p.id}"
        await _create_plan_graph_version(subsidy_id=p.subsidy_id, db=db, user=current_user, note=_pgv_note)

    # Владелец (2026-09-02): регистрируем запрос(ы) на согласование превышения ТЗ
    # над плановой позицией (собраны выше до мутаций, см. _tz_violations_put).
    if _tz_violations_put:
        await register_tz_excess_approvals(
            db, _tz_violations_put, subsidy_id=(data.subsidy_id or p.subsidy_id), current_user=current_user,
            context_label=f"сохранение закупки №{p.purchase_number or p.id}",
        )

    # Задача владельца (раздел E, 2026-09-21): регистрируем запрос(ы) на
    # согласование превышения ПО ТИПУ (собраны выше, см. _type_violations_put) —
    # мягко, в excess_warnings, как и остальные предупреждения этого PUT.
    if _type_violations_put:
        _excess_warnings.extend(await register_type_excess_approvals(
            db, _type_violations_put, subsidy_id=(data.subsidy_id or p.subsidy_id), current_user=current_user,
            context_label=f"сохранение закупки №{p.purchase_number or p.id}",
        ))

    # Владелец 09.11.2026, ложный 409 на закупке 4882: контроль жёсткого потолка
    # субсидии по итогам всех сохранённых позиций закупки (после flush и
    # деактивации осиротевших плановых позиций).
    if _ceiling_before is not None and p.subsidy_id:
        from app.services.subsidy_ceiling import assert_ceiling_not_worsened
        await assert_ceiling_not_worsened(db, p.subsidy_id, _ceiling_before)

    await db.commit()
    await db.refresh(p)

    # Phase 31: record EntityChange for each TRACKED_FIELD that changed (D-05..D-09)
    # Only record changes made by OTHER users (D-07: own changes are not highlighted)
    try:
        from app.models.entity_change import EntityChange as _EC
        _changes = []
        for _fname in PURCHASE_TRACKED_FIELDS:
            _old = _old_purchase_values.get(_fname)
            _new = getattr(p, _fname, None)
            _old_s = str(_old) if _old is not None else None
            _new_s = str(_new) if _new is not None else None
            if _old_s != _new_s:
                _changes.append(_EC(
                    entity_type='purchase',
                    entity_id=p.id,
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
        _log.getLogger(__name__).warning("entity_change record failed: %s", _exc)

    # ПРАВИЛО №6 (2026-09-07, группа D4): acceptance_doc_name/date/number/
    # amount — производный кэш, уже синхронизирован app.services.
    # acceptance_docs.replace_docs() выше (вызывается из setattr-цикла, если
    # acceptance_docs был в payload) — отдельный overlay здесь не нужен, base
    # ниже уже отдаёт актуальные значения колонок.

    # 12-02: Return suggestions if any + Владелец (2026-09-02): сообщить фронту,
    # сколько привязок feo_planned_item_id сброшено сменой категории шапки
    # (см. _reset_incompatible_item_feo_links) — чтобы показать предупреждение
    # "переопределите плановые позиции заново".
    # Владелец (2026-09-03): «перекос ветки — предупреждение, не блокировка» —
    # _excess_warnings (собраны выше у обеих точек assert_no_unapproved_excess
    # этого PUT) тоже требует явной сериализации через PurchaseOut, как и
    # suggested_feo_matches/_feo_links_reset — см. комментарий у create_purchase.
    #
    # ПРАВИЛО №6 (группа D5, QA round 2): «голый» return p (было раньше, когда
    # ни одно из условий выше не сработало) отдавал бы items сырыми колонками —
    # contractor_inn/name = NULL при заданном FK. Теперь ВСЕГДА строим base
    # через PurchaseOut и переопределяем items тем же _item_to_out, что и GET
    # (items_out_with_contractor_map — один SELECT на все позиции, без N+1;
    # второго сериализатора не заводим). PUT удаляет и пересоздаёт items выше
    # (delete+recreate) — `p`/`item.product`/`p.files` после db.refresh(p) НЕ
    # eager-loaded, лениво их дереференсить вне greenlet asyncpg = MissingGreenlet
    # (прод-инцидент, закупка 856, воспроизведён на позициях с product_id) —
    # перезагружаем через ЕДИНЫЙ загрузчик load_purchase_for_out (тот же, что
    # GET/POST), не голый refresh.
    p = await load_purchase_for_out(db, p.id)
    base = PurchaseOut.model_validate(p).model_dump()
    base["items"] = [io.model_dump() for io in await items_out_with_contractor_map(db, p.items)]
    if suggested_feo_matches:
        base["suggested_feo_matches"] = suggested_feo_matches
    base["feo_links_reset"] = _feo_links_reset
    if _excess_warnings:
        base["excess_warnings"] = _excess_warnings
    if _contract_fields_ignored:
        base["contract_fields_ignored"] = _contract_fields_ignored
    if _pruned_receipt_ids_put:
        base["deleted_receipt_ids"] = _pruned_receipt_ids_put
    # Контракт API (PLAN.md шаг 3, п. D, ревью 02.10.2026): `economy` — расчёт
    # (app.services.purchase_economy), не голая колонка БД (та больше не пишется).
    from app.services.purchase_economy import purchase_economy_bulk as _economy_bulk_update
    _econ_bucket_update = (await _economy_bulk_update(db, [p.id])).get(p.id)
    base["economy"] = _econ_bucket_update["economy"] if _econ_bucket_update else None
    base["economy_no_planned_price_items"] = _econ_bucket_update["unmeasured_total"] if _econ_bucket_update else 0
    base["economy_unmeasured_by_reason"] = dict(_econ_bucket_update["unmeasured_by_reason"]) if _econ_bucket_update else None
    return base


# Вынесено в app/services/temp_contract_number.py (ПРАВИЛО №5, рефакторинг
# 02.10.2026) — ре-экспорт под старым именем, т.к. app/services/documents/
# stages_load.py импортирует его отсюда (`from app.routers.purchases import
# is_framework_head, _generate_temp_contract_number`); второй копии тела нет.
from app.services.temp_contract_number import generate_temp_contract_number as _generate_temp_contract_number


# Phase 27.1 D-07: helper — авто-пересчёт purchase.contract_price = SUM(contract_items.total)
async def _recalc_contract_price_from_contract_items(purchase_id: int, db: AsyncSession) -> None:
    """Phase 27.1 D-07: авто-пересчёт purchase.contract_price = SUM(contract_items.total).

    Применимо: разовая (purchase_contract_type='single' или NULL), авансовая
    (purchase_method='advance'), дочерняя рамочного (parent_purchase_id IS NOT NULL).
    НЕ применимо для рамочного головного (framework_cumulative/framework_with_amount
    AND parent_purchase_id IS NULL) — manual entry сохраняется, см. is_framework_head().

    ПРАВИЛО №6 (2026-09-05): имя/сигнатура сохранены (внешние импорты —
    contract_items.py, тесты test_purchase_contract_price_recalc.py), тело —
    тонкая обёртка над единственным писателем денежных колонок,
    app.services.purchase_money_writer.recalc_purchase_money (та же логика
    рамочной головы там — FRAMEWORK_TYPES/is_head, зеркало is_framework_head()
    ниже в этом файле).
    """
    from app.services.purchase_money_writer import recalc_purchase_money
    p = await db.get(Purchase, purchase_id)
    if not p:
        return
    await recalc_purchase_money(db, p)
    await db.commit()


# Владелец (2026-09-01): «закупки после согласования есть возможность
# поменять категорию ФЭО, но это неправильно... остальным пользователям не
# должна предоставляться возможность менять после согласования» — с этого
# момента смена feo_category_id на закупке с approval_status='approved'
# запрещена обычным пользователям (422) и разрешена только суперадмину, но
# с уведомлением согласовавших + ответственного/назначенного по закупке.
# Вызывается и из PATCH (autosave — реальный вектор бага, фронт шлёт
# feo_category_id в serializeFormForAutosave), и из PUT (явный Save).
async def _guard_feo_category_change_after_approval(
    p: Purchase,
    new_feo_category_id,
    current_user,
    db: AsyncSession,
) -> None:
    if new_feo_category_id is None:
        return
    if new_feo_category_id == p.feo_category_id:
        return

    # Владелец (2026-09-20): «когда закупка создаётся из заявки — у неё нельзя
    # менять категорию ФЭО; из какой взяли, в такой и должна находиться; менять —
    # в плане и согласовывать до формирования закупки». Жёсткий замок — БЕЗ
    # суперадмин-обхода (в отличие от проверки согласования ниже): категория
    # закупки, рождённой из заявки, — производная от плана, а не самостоятельное
    # решение этой закупки. Проверяется ПЕРВОЙ, до approval_status ниже —
    # несогласованная закупка из заявки тоже не должна разъезжаться с планом.
    # getattr(..., None) — а не p.wish_id напрямую — ради обратной совместимости
    # с офлайн-тестами (test_feo_change_after_approval.py), где `p` — SimpleNamespace
    # без атрибута wish_id вовсе; на реальном Purchase (ORM) атрибут есть всегда.
    #
    # Баг 2026-09-29 (авансовый отчёт РЕЕ-2026-00960, purchase.id=960): у
    # АВАНСОВОГО отчёта wish_id ВСЕГДА проставлен — это заявка-компаньон «на
    # возмещение», заводится ПОСЛЕ закупки только для маршрута согласования
    # (см. create_purchase ниже, ветка is_advance, и
    # app/services/wish_advance_conversion.py) — категория закупки НЕ рождена
    # из этой заявки/плана, наоборот. Исключаем purchase_method == 'advance'
    # из замка — тот же предикат, что и на фронте
    # (utils/feoItemLock.ts::isPurchaseFeoHeaderLocked, ПРАВИЛО №6).
    # Владелец (2026-10-15): «почему я даже на уровне ХОЗЯИНА АККАУНТА не могу
    # поменять категорию ФЭО, хотя хозяин может всё» — хозяин аккаунта и
    # суперадмин (OWNER_ROLES) проходят оба замка ниже; согласовавшие и
    # ответственный получают уведомление (блок в конце функции).
    is_owner = getattr(current_user, "role", None) in OWNER_ROLES
    has_wish = getattr(p, "wish_id", None) is not None and getattr(p, "purchase_method", None) != "advance"
    if isinstance(p, Purchase) and has_wish:
        from_wish = (await db.execute(
            select(PurchaseItem.id)
            .where(PurchaseItem.purchase_id == p.id, PurchaseItem.from_plan.is_(True))
            .limit(1)
        )).scalar_one_or_none() is not None
    else:
        from_wish = has_wish
    if from_wish and not is_owner:
        raise HTTPException(
            422,
            detail={
                "code": "FEO_CATEGORY_LOCKED_FROM_WISH",
                "message": (
                    "Категория ФЭО закупки берётся из заявки и плана закупок — "
                    "изменить её можно только в плане, до формирования закупки"
                ),
            },
        )

    if p.approval_status != "approved" and not from_wish:
        return

    if not is_owner:
        raise HTTPException(
            422,
            detail={
                "code": "FEO_CATEGORY_LOCKED_AFTER_APPROVAL",
                "message": (
                    "Закупка уже согласована — менять категорию ФЭО нельзя. "
                    "Если нужно — снимите согласование или обратитесь к администратору."
                ),
            },
        )

    # Хозяин аккаунта / суперадмин: смена разрешена, но согласовавшие и
    # ответственный должны узнать.
    from app.notifications import notify_user, _esc, _purchase_url
    from app.models.purchase_approval import PurchaseApproval

    old_cat = await db.get(FeoCategory, p.feo_category_id) if p.feo_category_id else None
    new_cat = await db.get(FeoCategory, new_feo_category_id)
    old_name = old_cat.name if old_cat else "без категории"
    new_name = new_cat.name if new_cat else "—"
    actor_name = current_user.full_name or current_user.username
    when = datetime.now().strftime("%d.%m.%Y %H:%M")
    from app.services.purchase_label import purchase_label as _purchase_label_fmt
    text = (
        f"⚠️ <b>Категория ФЭО изменена {'после согласования' if p.approval_status == 'approved' else 'в закупке из заявки'}</b>\n\n"
        f"📌 Закупка {_purchase_label_fmt(p)}\n"
        f"👤 {_esc(actor_name)} изменил(а) {when}:\n"
        f"«{_esc(old_name)}» → «{_esc(new_name)}»"
    )

    recipient_ids: set[int] = set()
    result = await db.execute(
        select(PurchaseApproval.user_id).where(
            PurchaseApproval.purchase_id == p.id,
            PurchaseApproval.status == "approved",
            PurchaseApproval.user_id.isnot(None),
        )
    )
    for uid in result.scalars().all():
        recipient_ids.add(uid)
    if p.assigned_user_id:
        recipient_ids.add(p.assigned_user_id)

    for uid in recipient_ids:
        u = await db.get(User, uid)
        if u:
            await notify_user(u, text, button_url=_purchase_url(p.id), button_label="Открыть закупку")




# Владелец (2026-09-30, инцидент РЕЕ-2026-00973/заявка №95): subsidy_id —
# намеренно НЕ в PATCHABLE_FIELDS ниже, хотя фронт (CreateOrderView.vue,
# v-select #pub-target-subsidy) шлёт его именно через автосейв (PATCH),
# особенно для авансовых отчётов. Раньше поле молча отбрасывалось (не было в
# наборе вовсе) — субсидия, выбранная на форме, никогда не сохранялась.
# Обрабатывается ОТДЕЛЬНЫМ блоком перед общим циклом ниже (тот же приём, что
# и feo_category_id/_guard_feo_category_change_after_approval): нужны свои
# проверки (assert_subsidy_approved_for_binding + согласованность с
# feo_category_id) и свой статус-гейт, которых нет у остальных полей набора.
# Разрешена ТОЛЬКО на стадиях до договора — после него смена финансирования
# задним числом ломает уже подписанный договор. work_in_progress добавлен
# 29.10.2026 (разбиение заявки 226 на части): это стадия ДО 'contracted' в
# STATUS_ORDER (app/routers/purchases.py::STATUS_ORDER — work_in_progress
# идёт между plan_schedule и contracted) и НЕ входит в STAGE_STATUSES
# (app/services/purchase_split.py — набор стадий "уже в договоре"), т.е.
# никакого договора ещё нет и финансирование так же безопасно менять, как на
# plan_schedule.
SUBSIDY_PATCHABLE_STATUSES = {"draft", "wishes", "plan_schedule", "work_in_progress"}

# Владелец (2026-09-30): поля, которые PATCH тихо отбрасывает по замыслу
# (не баг, а задокументированное решение — см. комментарий у "acceptance_docs"
# ниже, ПРАВИЛО №6 D4) — не включаются в ignored_fields ответа, чтобы не пугать
# автосейв предупреждением на каждый чих. Любое ДРУГОЕ поле тела запроса, не
# входящее в PATCHABLE_FIELDS, теперь ПЕРЕЧИСЛЯЕТСЯ в ответе (ignored_fields) —
# раньше пропадало без следа (ровно так потерялся subsidy_id).
_PATCH_SILENTLY_IGNORED_LEGACY_FIELDS = {
    "acceptance_doc_name", "acceptance_doc_date", "acceptance_doc_number", "acceptance_doc_amount",
}

# Phase 26: автосохранение полей карточки закупки.
# Принимает произвольный частичный JSON; обновляет только переданные поля.
# Не пересчитывает items/НМЦК/contract_price (этим занимается PUT при явном Save).
PATCHABLE_FIELDS = {
    "subject", "item_name", "item_type", "description", "contractor_id", "feo_category_id",
    "purchase_method", "competitive_form", "purchase_contract_type",
    "contract_number", "contract_date", "contract_price", "contract_end_date",
    "contract_number_is_temporary",
    "nmck", "planned_total_price",
    "delivery_date", "delivery_location", "delivery_address",
    "delivery_region", "delivery_city", "delivery_street",
    "delivery_house", "delivery_building", "delivery_postcode",
    "submission_deadline", "service_term_mode", "service_start_date",
    "service_end_date", "service_term_days", "service_term_type",
    "service_deadline_date", "third_party_involved",
    "vat_applicable", "vat_rate", "vat_exemption_article", "vat_mode", "feo_per_item",
    "tz_vat_on_top", "contract_vat_on_top",
    # ПРАВИЛО №6 (2026-09-07, группа D4): acceptance_doc_name/date/number/amount
    # убраны из PATCHABLE_FIELDS — это производный кэш JSONB acceptance_docs
    # (app.services.acceptance_docs.sync_scalars, вызывается из replace_docs()
    # ниже, когда PATCH меняет "acceptance_docs"); прямая правка этих 4 полей
    # через PATCH теперь молча игнорируется (нет в PATCHABLE_FIELDS → цикл
    # ниже их не тронет).
    # Phase 24 D-08: JSONB-массив закрывающих документов (АКТ/УПД/СЧФ/ТТН/...)
    "acceptance_docs",
    "payment_doc_number", "payment_doc_date",
    "payment_amount", "country_origin", "purchase_basis",
    "responsible_person", "initiator_id", "subject_kind", "execution_term",
    "event_id", "delivery_location_kind", "region",
    # Phase 24: stages + financial plan
    "is_likely_needed", "is_prepayment", "prepayment_date", "prepayment_percent", "stage_label",
    "execution_term_changed",
    # Авансовый отчёт: кому возмещать
    "reimbursement_user_id",
    # Phase 28 B4: ответственный исполнитель
    "assigned_user_id",
    # Phase 26-K: доп. соглашение и дата заказа
    "agreement_number", "agreement_date", "order_date",
    # Phase 28: форма договора (выбор шаблона при генерации)
    "contract_form",
    # Методичка, приклеиваемая к договору (large / small / none)
    "methodology",
    # Phase 28: contract-specific поля (условия конкретного договора)
    'acceptance_term_days', 'penalty_rate', 'contractor_ogrnip_date',
    'repair_request_number',
    'commission_member_1_name', 'commission_member_2_name', 'commission_member_3_name',
    'advance_amount',
    # Phase 28: гарантия + ретроактивный договор (комментарии пользователя 2026-05-19)
    'warranty_period_days', 'warranty_period_unit', 'is_retroactive',
    # Phase 29: связь закупки с ТС
    'vehicle_id',
    # SN-UX: адресат служебной записки
    'service_note_to_user_id',
    # ЭТП: ссылка на конкурсную процедуру
    'etp_url',
    # Fabrikant: срок оплаты и дата рассмотрения заявок
    'payment_term_days', 'applications_review_date',
    # Fabrikant: «Без НМЦД» — единственное хранимое состояние (ПРАВИЛО №6),
    # читают/пишут и скачивание ZIP-пакета, и диалог отправки.
    'fabrikant_no_nmcd',
    # Импорт/экспорт: квартал обязательств и планируемый месяц платежа
    "commitment_quarter", "planned_payment_month",
    # Phase 28 T6/T7: условные блоки шаблонов + протокол/приказ закупки
    "delivery_by_supplier", "has_stages",
    "procurement_protocol_number", "procurement_order_number", "procurement_order_date",
    # Условия оплаты закупки — единственное хранимое состояние, читает
    # lot.payment Росэлторг.Бизнес (ПРАВИЛО №6, см.
    # app/models/purchase.py::payment_terms_type).
    "payment_terms_type", "payment_postpone_days", "payment_postpone_day_type", "payment_other_terms",
}


# Имена полей с типом DATE/DATETIME — для коэрсии строк в date-объекты в PATCH.
# Фронт шлёт ISO-строки ('2026-05-08'), asyncpg ожидает date()/datetime().
# Полный список из backend/app/models/purchase.py — все Column(Date)/Column(DateTime).
_DATE_FIELDS = {
    "contract_date", "execution_term", "execution_term_changed",
    "delivery_date", "acceptance_doc_date", "payment_doc_date",
    "contract_end_date", "service_start_date", "service_end_date",
    "procurement_planned_date", "service_deadline_date", "prepayment_date",
    # Phase 26-K
    "agreement_date", "order_date",
    # Phase 28
    "contractor_ogrnip_date",
    # Fabrikant
    "applications_review_date",
    "planned_payment_month",
    # Phase 28 T6/T7: дата приказа о закупке
    "procurement_order_date",
}
_DATETIME_FIELDS = {"submission_deadline", "service_note_at"}


def _coerce_patch_value(field: str, value):
    """Конвертирует ISO-строку в date/datetime для DATE-полей; пустые строки → None."""
    return coerce_patch_value(field, value, date_fields=_DATE_FIELDS, datetime_fields=_DATETIME_FIELDS)


@router.patch("/{pid}")
async def patch_purchase(
    pid: int,
    body: dict = Body(...),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # ИСПРАВЛЕНИЕ К2 (19.10.2026): см. update_purchase (PUT) выше — тот же гейт.
    from app.auth.object_visibility import ensure_purchase_visible
    await ensure_purchase_visible(current_user, pid, db)
    p = await db.get(Purchase, pid)
    if not p:
        raise HTTPException(404, "Not found")
    if not await _has_purchase_write_access(current_user, db):
        raise HTTPException(403, "Нет прав на редактирование этой закупки. Обратитесь к администратору организации.")

    # Phase 28 B4: нельзя снять ответственного через PATCH
    _assigned_user_id_changed_patch = False
    if "assigned_user_id" in (body or {}):
        val = body["assigned_user_id"]
        if val is None or val == 0:
            raise HTTPException(422, "Нельзя снять ответственного исполнителя")
        target = await db.get(User, val)
        if target is None:
            raise HTTPException(422, f"Пользователь {val} не найден")
        _assigned_user_id_changed_patch = val != p.assigned_user_id

    # Правило владельца (22.10.2026, расширено 28.10.2026 на assigned_user_id):
    # адресат служебной записки и ответственный исполнитель — только штат
    # организации субсидии. Проверяем, только если значение реально меняется
    # (см. docstring assert_service_note_people_in_staff).
    _sn_changes_patch = {}
    if "service_note_to_user_id" in (body or {}) and body["service_note_to_user_id"] != p.service_note_to_user_id:
        _sn_changes_patch["service_note_to_user_id"] = body["service_note_to_user_id"]
    if _assigned_user_id_changed_patch:
        _sn_changes_patch["assigned_user_id"] = body["assigned_user_id"]
    if _sn_changes_patch:
        from app.services.service_note_people import assert_service_note_people_in_staff
        await assert_service_note_people_in_staff(db, p, _sn_changes_patch)

    # Opportunistic backfill: первый PATCH (autosave) от user'а закрепляет
    # за ним legacy-закупку без assigned_user_id — иначе после save она опять
    # пропадёт из его OrdersView.
    if p.assigned_user_id is None and "assigned_user_id" not in (body or {}):
        p.assigned_user_id = current_user.id

    # Владелец (2026-09-01): категория ФЭО после согласования — см.
    # _guard_feo_category_change_after_approval. autosave — реальный
    # вектор бага (форма шлёт feo_category_id в каждом PATCH).
    _old_feo_category_id_patch = p.feo_category_id
    if "feo_category_id" in (body or {}):
        _new_feo_cat = _coerce_patch_value("feo_category_id", body["feo_category_id"])
        await _guard_feo_category_change_after_approval(p, _new_feo_cat, current_user, db)

    # phase26-j-1 (fix): запоминаем contract_id ДО setattr, чтобы sync вызвался
    # только при реальном изменении FK, а не на каждый autosave с тем же contract_id.
    old_contract_id_patch = p.contract_id

    # ПРАВИЛО №6 (2026-09-07, группа D7): та же логика, что в PUT выше — при
    # заданном contract_id шапка договора приходит ТОЛЬКО из Contract (для рамочных договоров).
    _resolved_contract_id_patch = (body or {}).get('contract_id', p.contract_id)
    _linked_contract_patch = await db.get(Contract, _resolved_contract_id_patch) if _resolved_contract_id_patch else None
    _contract_fields_ignored_patch: list[str] = []

    changed: list[str] = []

    # Условия оплаты закупки — валидация значения: тип из допустимых 4,
    # дни отсрочки > 0, текст для «Иное» непустой. Как
    # и у остальных полей с собственными проверками выше — отдельным блоком
    # до generic-цикла (PATCHABLE_FIELDS его потом просто сохранит).
    if "payment_terms_type" in (body or {}):
        _new_terms_type = body["payment_terms_type"]
        _allowed_terms_types = {"postpayment", "postponement", "prepayment", "other"}
        if _new_terms_type not in _allowed_terms_types:
            raise HTTPException(422, f"Недопустимый тип условий оплаты: {_new_terms_type}")
    if body.get("payment_postpone_days") is not None:
        _days = body["payment_postpone_days"]
        if not isinstance(_days, (int, float)) or _days <= 0:
            raise HTTPException(422, "Количество дней отсрочки должно быть положительным числом")
    if "payment_postpone_day_type" in (body or {}) and body["payment_postpone_day_type"] is not None:
        if body["payment_postpone_day_type"] not in {"calendar", "work"}:
            raise HTTPException(422, f"Недопустимый тип дней отсрочки: {body['payment_postpone_day_type']}")

    # Владелец (2026-09-30, инцидент РЕЕ-2026-00973/заявка №95): субсидия —
    # см. докстринг у SUBSIDY_PATCHABLE_STATUSES выше. Обрабатывается здесь
    # (до generic-цикла), а не через PATCHABLE_FIELDS, потому что нужны
    # проверки, которых у остальных полей набора нет: субсидия не черновик
    # (та же assert_subsidy_approved_for_binding, что и в PUT/create) и
    # согласованность с уже выбранной (или приходящей этим же PATCH)
    # категорией ФЭО — FeoCategory.subsidy_id NOT NULL/FK, категория
    # принадлежит ровно одной субсидии (см. models/feo_category.py).
    _subsidy_id_ignored_patch = False
    if "subsidy_id" in (body or {}):
        _new_subsidy_id_patch = _coerce_patch_value("subsidy_id", body["subsidy_id"])
        if _new_subsidy_id_patch == p.subsidy_id:
            # Автосейв прислал ТО ЖЕ значение, что уже стоит в карточке (поле
            # не менялось, просто ушло в общем payload формы) — отбрасывать
            # его как "ignored" незачем даже на статусе после договора: это
            # не попытка смены субсидии, баг (задача 29.10.2026, разбиение
            # заявки 226: часть унаследовала status='plan_schedule', но тост
            # «Субсидия (закупка уже на стадии договора)» всплывал и на НЕМ,
            # а исходная цель этого гейта — реальная ПРАВКА subsidy_id).
            pass
        elif p.status not in SUBSIDY_PATCHABLE_STATUSES:
            # После договора смена финансирования задним числом ломает уже
            # подписанный договор — как и раньше, значение отбрасывается, но
            # теперь ЯВНО (см. ignored_fields в ответе), не молча.
            _subsidy_id_ignored_patch = True
        else:
            from app.services.subsidy_draft_guard import assert_subsidy_approved_for_binding
            await assert_subsidy_approved_for_binding(db, _new_subsidy_id_patch)
            _effective_feo_cat_for_subsidy_check = (
                _coerce_patch_value("feo_category_id", body["feo_category_id"])
                if "feo_category_id" in (body or {}) else p.feo_category_id
            )
            if _new_subsidy_id_patch and _effective_feo_cat_for_subsidy_check:
                _cat_row_for_subsidy_check = await db.get(FeoCategory, _effective_feo_cat_for_subsidy_check)
                if _cat_row_for_subsidy_check and _cat_row_for_subsidy_check.subsidy_id != _new_subsidy_id_patch:
                    raise HTTPException(
                        422,
                        detail={
                            "code": "FEO_CATEGORY_SUBSIDY_MISMATCH",
                            "message": (
                                f"Категория ФЭО «{_cat_row_for_subsidy_check.name}» относится к другой "
                                "субсидии — сначала снимите категорию ФЭО или выберите категорию из "
                                "новой субсидии."
                            ),
                        },
                    )
            p.subsidy_id = _new_subsidy_id_patch
            changed.append("subsidy_id")

    for k, v in (body or {}).items():
        if k not in PATCHABLE_FIELDS:
            continue
        if not hasattr(p, k):
            continue
        if _resolved_contract_id_patch and is_framework_contract(_linked_contract_patch):
            if k in CONTRACT_HEADER_FIELDS:
                _contract_fields_ignored_patch.append(k)
                continue
            if k == "contract_end_date" and _linked_contract_patch.end_date is not None:
                _contract_fields_ignored_patch.append(k)
                continue
        v = _coerce_patch_value(k, v)
        if getattr(p, k) != v:
            # ПРАВИЛО №6: acceptance_docs — единственный писатель
            # app.services.acceptance_docs.replace_docs (dedup + flag_modified).
            if k == "acceptance_docs":
                _acc_docs.replace_docs(p, v)
            else:
                setattr(p, k, v)
            changed.append(k)

    if _linked_contract_patch and not is_framework_contract(_linked_contract_patch):
        if p.contract_number and not p.contract_number.startswith("ВРЕМ-"):
            p.contract_number_is_temporary = False
        sync_single_contract_from_purchase(p, _linked_contract_patch)
    # phase26-j-1 (fix): sync только при ИЗМЕНЕНИИ contract_id, иначе ручные правки
    # contract_number перетираются на каждом autosave (Phase 26 patches шлют contract_id вместе с другими полями).
    if p.contract_id and p.contract_id != old_contract_id_patch:
        await _sync_purchase_from_contract(p, db)
        for f in ("contract_number", "contract_date", "purchase_contract_type"):
            if f not in changed:
                changed.append(f)
    # Phase 26-Z: при установке contractor_id на закупке — проставить во все
    # позиции без указанного контрагента (наследование одним подрядчиком).
    if p.contractor_id and "contractor_id" in changed:
        from app.models.purchase_item import PurchaseItem as _PI
        from app.models.contractor import Contractor as _Ctr
        c_row = await db.get(_Ctr, p.contractor_id)
        if c_row:
            upd_q = await db.execute(
                select(_PI).where(_PI.purchase_id == p.id, _PI.contractor_id.is_(None))
            )
            for it in upd_q.scalars().all():
                # ПРАВИЛО №6 (группа D5): единственный писатель — item_contractor.set_item_contractor.
                set_item_contractor(it, contractor=c_row)

    # Владелец (2026-09-02): смена категории ФЭО шапки закупки — см.
    # _reset_incompatible_item_feo_links. autosave (этот PATCH) — основной
    # вектор бага, форма не шлёт items, поэтому чиним привязки уже
    # существующих PurchaseItem напрямую.
    _feo_links_reset = 0
    if "feo_category_id" in changed:
        from app.models.purchase_item import PurchaseItem as _PIFeo
        _items_for_feo_reset = (await db.execute(
            select(_PIFeo).where(_PIFeo.purchase_id == p.id)
        )).scalars().all()
        _feo_links_reset = await _reset_incompatible_item_feo_links(
            _items_for_feo_reset, _old_feo_category_id_patch, p.feo_category_id,
            bool(p.feo_per_item), db,
        )

    # Владелец (2026-09-30, инцидент РЕЕ-2026-00973/заявка №95): авансовый —
    # заявка-компаньон ЗЕРКАЛО закупки при ЛЮБОМ статусе (тот же принцип, что
    # уже применён в update_purchase к содержимому позиций/цене/названию, см.
    # комментарий там). PUT пересобирает WishItems при каждом сохранении, но
    # шапку (subsidy_id/feo_category_id/event_id) там никто не зеркалил, а
    # именно этот PATCH — единственный канал, которым фронт вообще шлёт
    # subsidy_id (см. CreateOrderView.vue::serializeFormForAutosave) — был
    # реальным путём расхождения. ПРАВИЛО №6: общий хелпер в
    # app/services/advance_wish_sync.py, не вторая копия.
    _wish_header_synced: list[str] = []
    if p.purchase_method == "advance" and p.wish_id and any(
        f in changed
        for f in (
            "subsidy_id", "feo_category_id", "event_id",
            "reimbursement_user_id", "subject",
            "total_nmck", "planned_total_price", "contract_price",
        )
    ):
        from app.models.wish import Wish as _WishHdrPatch
        from app.services.advance_title import build_advance_wish_title
        from app.services.advance_wish_sync import sync_wish_header_from_purchase
        _wish_hdr_patch = await db.get(_WishHdrPatch, p.wish_id)
        if _wish_hdr_patch and getattr(_wish_hdr_patch, "source", None) == "advance_report":
            _wish_header_synced = sync_wish_header_from_purchase(_wish_hdr_patch, p)
            _wish_hdr_patch.title = await build_advance_wish_title(
                db,
                p,
                number=p.registry_number or p.purchase_number or p.id,
            )

    # Владелец (2026-09-30): PATCH больше не отбрасывает непатчабельные поля
    # молча — раньше subsidy_id пропадал без следа именно так. Всё, что
    # пришло в теле запроса, но не входит в PATCHABLE_FIELDS и не входит в
    # заведомо-игнорируемый legacy-набор (см. _PATCH_SILENTLY_IGNORED_LEGACY_FIELDS,
    # ПРАВИЛО №6 D4 — это осознанное решение, не баг), перечисляется в ответе,
    # чтобы фронт мог предупредить пользователя (см. usePurchaseAutosave/
    # performAutosave в CreateOrderView.vue).
    _ignored_fields_patch = [
        k for k in (body or {}).keys()
        if k not in PATCHABLE_FIELDS
        and k != "subsidy_id"
        and k not in _PATCH_SILENTLY_IGNORED_LEGACY_FIELDS
    ]
    if _subsidy_id_ignored_patch:
        _ignored_fields_patch.append("subsidy_id")
    _ignored_fields_patch.sort()

    if changed:
        await db.commit()
        await db.refresh(p)
    return {
        "id": p.id, "changed": changed, "feo_links_reset": _feo_links_reset,
        "contract_fields_ignored": _contract_fields_ignored_patch,
        "ignored_fields": _ignored_fields_patch,
        "wish_header_synced": _wish_header_synced,
    }


class _ActualizeContractNumberBody(BaseModel):
    # Не передан/None — подтвердить ТЕКУЩИЙ (технический) номер как окончательный.
    # Передан — записать его как новый номер договора.
    contract_number: Optional[str] = None
    contract_date: Optional[date] = None


@router.post("/{pid}/actualize-contract-number")
async def actualize_contract_number(
    pid: int,
    body: _ActualizeContractNumberBody,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Владелец (2026-08-31): актуализация технического номера договора
    рамочной головы — «подтвердить проставленный тобой или задать новый».

    body.contract_number передан → записывается как новый номер (+ дата, если
    передана). body.contract_number пуст/не передан → текущий номер (в т.ч.
    технический «ВРЕМ-...») подтверждается как окончательный без изменений.
    В обоих случаях флаг contract_number_is_temporary снимается.
    """
    p = await db.get(Purchase, pid)
    if not p:
        raise HTTPException(404, "Закупка не найдена")
    if not await _has_purchase_write_access(current_user, db):
        raise HTTPException(403, "Нет прав на редактирование этой закупки. Обратитесь к администратору организации.")
    if body.contract_number:
        p.contract_number = body.contract_number.strip()
        if body.contract_date:
            p.contract_date = body.contract_date
    p.contract_number_is_temporary = False
    await db.commit()
    await db.refresh(p)
    return {
        "id": p.id,
        "contract_number": p.contract_number,
        "contract_date": p.contract_date,
        "contract_number_is_temporary": p.contract_number_is_temporary,
    }


# Шаг 2 «план ≠ факт»: с этих статусов закупка считается объявленной — количество/
# цена ТЗ позиции замораживаются (иначе правка «съедает» зафиксированный план,
# см. purchase_items.planned_* и compute_feo_plan_tree). Итоговую цену по факту
# закупки/КП вносят в подстроке «Договор» позиции (contract_items), не здесь.
TZ_FROZEN_STATUSES = {"work_in_progress", "contracted", "ordered", "delivered", "paid"}


async def _recalc_purchase_totals(p: Purchase, db: AsyncSession) -> None:
    """Пересчёт сумм закупки из позиций (та же логика, что в update_purchase).

    ПРАВИЛО №6 (2026-09-05): тонкая обёртка над app.services.purchase_money_
    writer.recalc_purchase_money — единственным писателем денежных колонок
    закупки. Раньше эта функция сама писала `contract_price = Σ purchase_items`
    в ЛЮБОМ статусе (в т.ч. до договора) — то самое «второе перо», конкурирующее
    с `_recalc_contract_price_from_contract_items` (источник истины —
    Σ contract_items.total). Новый писатель это устраняет: contract_price до
    договора (нет ContractItem) больше не трогается — см. докстринг
    purchase_money_writer.py.
    """
    from app.services.purchase_money_writer import recalc_purchase_money
    await recalc_purchase_money(db, p)


async def delete_purchase_core(
    p: Purchase, db: AsyncSession, *, delete_linked_wishes: bool = False
) -> None:
    """Тело удаления ОДНОЙ закупки — единственная реализация (ПРАВИЛО №6),
    переиспользуется `delete_purchase` (DELETE /api/purchases/{pid}),
    `bulk_delete_purchases` и `app.routers.wish_distribution_reset`
    (DELETE /api/wishes/{id}/distribution, сброс разбивки заявки — удаляет
    «пустые» скрытые закупки заявки целиком, чтобы повторное согласование
    создало их заново по target_column_key).
    Связанные ссылки без безопасного DB-каскада зачищаются через
    `cleanup_purchase_before_delete`; остальные каскады — на уровне БД/ORM.
    При `delete_linked_wishes=True` (ручное удаление) также удаляет связанные
    заявки `Wish`, если к ним не привязаны другие живые закупки.
    Commit НЕ делает — это на вызывающем."""
    from app.services.purchase_delete import cleanup_purchase_before_delete
    await cleanup_purchase_before_delete(p.id, db, delete_linked_wishes=delete_linked_wishes)
    await db.delete(p)


@router.delete("/{pid}")
async def delete_purchase(
    pid: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    from app.auth.object_visibility import ensure_purchase_visible
    p = await ensure_purchase_visible(current_user, pid, db)
    # 27.4-09: авансовый owner может удалить свой отчёт; остальным нужен tab 'purchases'
    from app.auth.permissions import can_manage_purchase
    if not await can_manage_purchase(current_user, p, db):
        raise HTTPException(403, "Нет прав на удаление: нужна вкладка «Закупки» (роль менеджер и выше) либо авторство своего авансового отчёта")
    await delete_purchase_core(p, db, delete_linked_wishes=True)
    await db.commit()
    return {"ok": True}


class PurchaseMergeRequest(BaseModel):
    target_purchase_id: int
    source_purchase_ids: List[int]


@router.post("/merge")
async def merge_purchases_endpoint(
    data: PurchaseMergeRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Объединение нескольких закупок в одну (задача владельца 03.11.2026)."""
    from app.services.purchase_merge import merge_purchases
    return await merge_purchases(
        db=db,
        target_purchase_id=data.target_purchase_id,
        source_purchase_ids=data.source_purchase_ids,
        current_user=current_user,
    )




# Ленивый ре-экспорт (PEP 562 module __getattr__) символов, которые уехали в
# новые routers/purchase_*.py, но тесты и (в одном случае) другой роутер всё
# ещё обращаются к ним через app.routers.purchases / `pr.<имя>` (pr = import
# app.routers.purchases as pr). Модуль-ядро НЕ импортирует новые роутеры на
# уровне модуля — иначе цикл (эти роутеры сами импортируют is_framework_head/
# _has_purchase_write_access/_recalc_purchase_totals/TZ_FROZEN_STATUSES/
# _sync_purchase_from_contract ИЗ этого модуля при загрузке) — сам импорт
# происходит только по факту обращения к атрибуту, когда оба модуля уже
# полностью загружены.
#   _build_framework_chain_approvals, patch_purchase_item — тестами вызываются
#   напрямую как функции (asyncio.run(pr.patch_purchase_item(...))).
#   _ItemPatchBody — тестами конструируется напрямую (pr._ItemPatchBody(...))
#   как тело запроса для patch_purchase_item, минуя HTTP.
_LAZY_REEXPORTS = {
    "_build_framework_chain_approvals": "app.routers.purchase_ops",
    "patch_purchase_item": "app.routers.purchase_items_edit",
    "_ItemPatchBody": "app.routers.purchase_items_edit",
}


def __getattr__(name):
    module_path = _LAZY_REEXPORTS.get(name)
    if module_path is not None:
        import importlib
        return getattr(importlib.import_module(module_path), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
