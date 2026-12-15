"""Unit-тесты переноса типа (товары/услуги), ответственного исполнителя и НДС
при переходе Заявка → Закупка и при разбиении закупки (без зависимости от Docker/БД).
"""
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.routers.purchases import PATCHABLE_FIELDS
from app.routers.wish_convert import convert_wish
from app.routers.wish_transitions import patch_wish_execution
from app.routers.wishes import update_wish
from app.schemas.wishes import WishCreate, WishExecutionPatch, WishUpdate
from app.services.item_types import derive_purchase_item_type
from app.services.purchase_split import split_purchase_core
from app.services.wish_distribution import _distribute_wish_to_purchases, _sync_purchase_from_wish
from app.services.wish_multi_sync import sync_multi_purchase_from_wish


def _make_res(items):
    res = MagicMock()
    res.scalars.return_value.all.return_value = list(items)
    res.scalar_one_or_none.return_value = items[0] if items else None
    return res


def _wish_obj(**overrides):
    base = dict(
        id=20, org_id=1, subsidy_id=3, feo_category_id=4, event_id=None,
        title="Тестовая заявка", justification="Надо", created_by=2, assigned_to=3,
        executor_id=99, execution_deadline=date(2026, 12, 25), quantity=1,
        estimated_price=1000, status="approved", approved_by=None, purchase_id=None,
        source=None, feo_per_item=False, vat_mode="uniform", vat_applicable=False,
        vat_rate=None, vat_exemption_article="ст. 149 НК РФ", tz_vat_on_top=False,
        contractor_id=None, contractor_name=None, contract_form=None, contract_id=None,
        category=None, tz_not_required=False, tz_waived_by_user_id=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _wish_item(**overrides):
    base = dict(
        id=101, product_id=None, item_name="Позиция", item_type="товар",
        quantity=1, unit="шт", unit_price=1000, total_price=1000,
        extra_attrs={}, item_form=None, country_origin="РФ", feo_category_id=4,
        feo_planned_item_id=10, over_plan=False, needed_date=date(2026, 12, 25),
        vat_rate=None, vat_on_top=False, from_plan=False, tz_description=None,
        target_column_key=None, product=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_derive_purchase_item_type_cases():
    assert derive_purchase_item_type([SimpleNamespace(item_type="товар"), {"item_type": "Товар"}]) == "товар"
    assert derive_purchase_item_type([SimpleNamespace(item_type="услуга"), SimpleNamespace(item_type="работа")]) == "услуга"
    assert derive_purchase_item_type([SimpleNamespace(item_type="товар"), SimpleNamespace(item_type="услуга")]) == "mixed"
    assert derive_purchase_item_type([SimpleNamespace(item_type="товар"), SimpleNamespace(item_type="работа")]) == "mixed"
    assert derive_purchase_item_type([], wish=SimpleNamespace(category="Услуги", contract_form=None)) == "услуга"
    assert derive_purchase_item_type([], wish=SimpleNamespace(category="Товар", contract_form=None)) == "товар"
    assert derive_purchase_item_type([], wish=SimpleNamespace(category=None, contract_form="goods_single")) == "товар"
    assert derive_purchase_item_type([], contract_form="services_food") == "услуга"
    assert derive_purchase_item_type([], contract_form="repair_vehicle") == "услуга"
    assert derive_purchase_item_type([], contract_form="gph_individual") == "услуга"
    assert derive_purchase_item_type([SimpleNamespace(item_type=None)]) is None


def test_purchases_patchable_fields_includes_item_type():
    assert "item_type" in PATCHABLE_FIELDS


def test_wish_schemas_executor_fields_and_blank_coercion():
    wc = WishCreate(title="Тест", executor_id=42, execution_deadline="")
    assert wc.executor_id == 42 and wc.execution_deadline is None

    wu = WishUpdate.model_validate({"executor_id": None, "execution_deadline": ""})
    assert {"executor_id", "execution_deadline"} <= wu.model_fields_set
    assert wu.executor_id is None and wu.execution_deadline is None

    wep = WishExecutionPatch.model_validate({"executor_id": None, "execution_deadline": ""})
    assert {"executor_id", "execution_deadline"} <= wep.model_fields_set
    assert wep.execution_deadline is None


@pytest.mark.asyncio
async def test_patch_wish_execution_sets_and_clears_executor_fields():
    wish = _wish_obj(
        id=10, status="submitted", assigned_to=7, executor_id=5,
        execution_deadline=date(2026, 12, 31), items=[],
    )
    user = SimpleNamespace(id=7, role="manager", full_name="Менеджер", username="mgr")
    db = MagicMock(execute=AsyncMock(), commit=AsyncMock())

    with (
        patch("app.routers.wishes._load_wish", AsyncMock(return_value=wish)),
        patch("app.routers.wishes._is_saas", return_value=False),
        patch("app.routers.wishes._enrich", side_effect=lambda w: w),
        patch("app.services.wish_access.ensure_wish_read_access", AsyncMock()),
        patch("app.services.feo_effective_category.replace_wish_auto_planned_items_on_category_change", AsyncMock()),
    ):
        await patch_wish_execution(10, WishExecutionPatch.model_validate({}), db=db, current_user=user)
        assert wish.executor_id == 5 and wish.execution_deadline == date(2026, 12, 31)

        await patch_wish_execution(
            10, WishExecutionPatch.model_validate({"executor_id": None, "execution_deadline": None}),
            db=db, current_user=user,
        )
        assert wish.executor_id is None and wish.execution_deadline is None


@pytest.mark.asyncio
async def test_update_wish_sets_and_clears_executor_via_model_fields_set():
    wish = _wish_obj(id=11, status="draft", created_by=7, assigned_to=7, executor_id=None, execution_deadline=None, items=[])
    user = SimpleNamespace(id=7, role="admin", full_name="Админ", username="admin")
    db = MagicMock(commit=AsyncMock(), flush=AsyncMock(), add=MagicMock())

    with (
        patch("app.routers.wishes._load_wish", AsyncMock(return_value=wish)),
        patch("app.routers.wishes._is_saas", return_value=True),
        patch("app.routers.wishes._enrich", side_effect=lambda w: w),
        patch("app.services.wish_access.ensure_wish_read_access", AsyncMock()),
        patch("app.services.wish_tz_warnings.wish_tz_over_plan_warnings", AsyncMock(return_value=[])),
    ):
        await update_wish(
            11, WishUpdate.model_validate({"executor_id": 15, "execution_deadline": "2026-12-20"}),
            db=db, current_user=user,
        )
        assert wish.executor_id == 15 and wish.execution_deadline == date(2026, 12, 20)

        await update_wish(
            11, WishUpdate.model_validate({"executor_id": None, "execution_deadline": None}),
            db=db, current_user=user,
        )
        assert wish.executor_id is None and wish.execution_deadline is None


@pytest.mark.asyncio
async def test_convert_wish_transfers_item_type_and_executor():
    wish = _wish_obj(id=20, contract_form="services")
    wi = _wish_item(id=101, item_name="Ремонт оборудования", item_type="услуга", vat_rate="Без НДС")
    added = []
    db = MagicMock(
        execute=AsyncMock(side_effect=[_make_res([]), _make_res([wi])]),
        add=added.append,
        flush=AsyncMock(side_effect=lambda: setattr(added[0], "id", 555) if added and getattr(added[0], "id", None) is None else None),
        commit=AsyncMock(),
    )
    user = SimpleNamespace(id=3, role="admin")

    with (
        patch("app.routers.wishes._load_wish", AsyncMock(return_value=wish)),
        patch("app.routers.wishes._is_saas", return_value=False),
        patch("app.routers.wish_convert.get_org_filter", return_value=None),
        patch("app.routers.wishes._ensure_no_pending_approvals", AsyncMock()),
        patch("app.routers.wishes._is_meaningful_item", return_value=True),
        patch("app.routers.wishes._ensure_feo_categories_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_planned_items_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_needed_dates", AsyncMock()),
        patch("app.routers.wishes._eff_date", return_value=date(2026, 12, 25)),
        patch("app.routers.wishes._collect_excess_warnings", AsyncMock(return_value=[])),
        patch("app.services.product_catalog_match.find_products_by_normalized_names", AsyncMock(return_value={})),
        patch("app.services.plan_autoassign.auto_assign_planned_items", AsyncMock()),
        patch("app.services.tz_excess_approval.collect_tz_over_plan_violations", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.register_tz_excess_approvals", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.collect_type_excess_violations", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.register_type_excess_approvals", AsyncMock(return_value=[])),
        patch("app.services.plan_duplicate_warning.collect_plan_duplicate_warnings", AsyncMock(return_value=[])),
        patch("app.services.purchase_money_writer.recalc_purchase_money", AsyncMock()),
    ):
        res = await convert_wish(20, MagicMock(approved_price=None, approved_quantity=None, subsidy_id=None), db=db, current_user=user)

    p = added[0]
    assert res["purchase_id"] == 555
    assert p.item_type == "услуга"
    assert p.assigned_user_id == 99
    assert p.vat_applicable is False
    assert p.vat_exemption_article == "ст. 149 НК РФ"


@pytest.mark.asyncio
async def test_convert_wish_existing_syncs_executor_id():
    wish = _wish_obj(id=21, executor_id=88)
    ep = SimpleNamespace(
        id=700, registry_number="РЕЕ-2026-00700", status="plan_schedule",
        assigned_user_id=1, contractor_id=None, contract_form=None,
        contract_id=None, purchase_contract_type=None,
    )
    db = MagicMock(execute=AsyncMock(return_value=_make_res([ep])), commit=AsyncMock(), flush=AsyncMock())
    user = SimpleNamespace(id=3, role="admin")

    with (
        patch("app.routers.wishes._load_wish", AsyncMock(return_value=wish)),
        patch("app.routers.wishes._is_saas", return_value=False),
        patch("app.routers.wish_convert.get_org_filter", return_value=None),
        patch("app.routers.wishes._ensure_no_pending_approvals", AsyncMock()),
        patch("app.routers.wishes._sync_purchase_from_wish", AsyncMock(return_value=None)),
        patch("app.routers.wishes._collect_excess_warnings", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.register_tz_excess_approvals", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.collect_type_excess_violations", AsyncMock(return_value=[])),
        patch("app.routers.wish_convert.register_type_excess_approvals", AsyncMock(return_value=[])),
    ):
        await convert_wish(21, MagicMock(), db=db, current_user=user)

    assert ep.assigned_user_id == 88


@pytest.mark.asyncio
async def test_distribute_wish_to_purchases_sets_derived_item_type():
    wish = _wish_obj(id=30, status="submitted", executor_id=77)
    wi1 = _wish_item(id=201, item_name="Ноутбук", item_type="товар", total_price=50000)
    wi2 = _wish_item(id=202, item_name="Настройка", item_type="услуга", total_price=10000)
    added = []

    async def _flush():
        for obj in added:
            if getattr(obj, "id", None) is None and hasattr(obj, "wish_id"):
                obj.id = 801

    db = MagicMock(
        execute=AsyncMock(side_effect=[_make_res([]), _make_res([wi1, wi2])]),
        add=added.append,
        flush=AsyncMock(side_effect=_flush),
    )
    user = SimpleNamespace(id=3, org_id=1, role="admin")

    with (
        patch("app.routers.wishes._is_meaningful_item", return_value=True),
        patch("app.routers.wishes._ensure_feo_categories_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_planned_items_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_needed_dates", AsyncMock()),
        patch("app.routers.wishes._eff_date", return_value=date(2026, 12, 28)),
        patch("app.services.wish_distribution.backfill_wish_items_product_ids", AsyncMock(return_value={})),
        patch("app.services.wish_distribution._auto_assign_planned_items", AsyncMock()),
        patch("app.services.wish_distribution.collect_tz_over_plan_violations", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution._collect_excess_warnings", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution.register_tz_excess_approvals", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution.collect_type_excess_violations", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution.register_type_excess_approvals", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution._create_assignment_chat_room", AsyncMock(return_value=1)),
        patch("app.services.purchase_money_writer.recalc_purchase_money", AsyncMock()),
    ):
        ids = await _distribute_wish_to_purchases(wish, db, user, split=False)

    assert ids == [801]
    purchase = next(o for o in added if getattr(o, "id", None) == 801)
    assert purchase.item_type == "mixed"
    assert purchase.assigned_user_id == 77


@pytest.mark.asyncio
async def test_sync_purchase_from_wish_and_multi_sync_update_item_type_and_executor():
    wish = _wish_obj(id=40, executor_id=55, vat_exemption_article="п.2 ст.346.11 НК РФ")
    wi = _wish_item(id=301, item_name="Монтаж", item_type="работа", total_price=5000, target_column_key="services")
    pi = SimpleNamespace(id=401, purchase_id=901, wish_item_id=301, item_name="Монтаж", item_type="товар", quantity=1, total_price=5000)
    p = SimpleNamespace(
        id=901, registry_number="РЕЕ-2026-00901", status="wishes", subject="Старое", item_name="Старое",
        subsidy_id=3, feo_category_id=4, feo_per_item=False, event_id=None, assigned_user_id=1,
        contractor_id=None, contract_form=None, item_type="товар", vat_mode="uniform",
        vat_applicable=True, vat_rate=20, vat_exemption_article=None, tz_vat_on_top=False, planned_quantity=1,
    )
    db = MagicMock(execute=AsyncMock(side_effect=[_make_res([wi]), _make_res([pi])]), flush=AsyncMock())

    def _sync_fields(pi_arg, wi_arg, _wish):
        pi_arg.item_type = wi_arg.item_type
        return {"changed_entry": None, "conflicts": []}

    with (
        patch("app.routers.wishes._is_meaningful_item", return_value=True),
        patch("app.routers.wishes._ensure_feo_categories_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_planned_items_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_needed_dates", AsyncMock()),
        patch("app.routers.wishes._eff_date", return_value=date(2026, 12, 29)),
        patch("app.services.wish_distribution._auto_assign_planned_items", AsyncMock()),
        patch("app.services.wish_distribution._backfill_item_type_from_plan", AsyncMock()),
        patch("app.services.wish_distribution.collect_tz_over_plan_violations", AsyncMock(return_value=[])),
        patch("app.services.wish_purchase_item_field_sync.sync_purchase_item_fields_from_wish_item", side_effect=_sync_fields),
        patch("app.services.purchase_money_writer.recalc_purchase_money", AsyncMock()),
    ):
        await _sync_purchase_from_wish(wish, [p], db)

    assert p.item_type == "услуга" and p.assigned_user_id == 55

    p1 = SimpleNamespace(id=902, registry_number="РЕЕ-2026-00902", status="wishes", subject="Ч1", item_name="Ч1", assigned_user_id=1, contract_form=None, item_type=None)
    p2 = SimpleNamespace(id=903, registry_number="РЕЕ-2026-00903", status="wishes", subject="Ч2", item_name="Ч2", assigned_user_id=2, contract_form=None, item_type=None)
    wi_g = _wish_item(id=302, item_name="Товар 1", item_type="товар", total_price=100, target_column_key="g")
    wi_s = _wish_item(id=303, item_name="Услуга 1", item_type="услуга", total_price=200, target_column_key="s")
    pi_g = SimpleNamespace(id=402, purchase_id=902, wish_item_id=302, item_name="Товар 1", item_type="товар", quantity=1, total_price=100)
    pi_s = SimpleNamespace(id=403, purchase_id=903, wish_item_id=303, item_name="Услуга 1", item_type="услуга", quantity=1, total_price=200)
    db_m = MagicMock(execute=AsyncMock(side_effect=[_make_res([wi_g, wi_s]), _make_res([pi_g, pi_s])]), flush=AsyncMock())

    with (
        patch("app.routers.wishes._is_meaningful_item", return_value=True),
        patch("app.routers.wishes._ensure_feo_categories_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_planned_items_assigned", AsyncMock()),
        patch("app.routers.wishes._ensure_needed_dates", AsyncMock()),
        patch("app.routers.wishes._eff_date", return_value=date(2026, 12, 29)),
        patch("app.services.plan_autoassign.auto_assign_planned_items", AsyncMock()),
        patch("app.services.plan_autoassign.backfill_item_type_from_plan", AsyncMock()),
        patch("app.services.tz_excess_approval.collect_tz_over_plan_violations", AsyncMock(return_value=[])),
        patch("app.services.wish_distribution.backfill_wish_items_product_ids", AsyncMock(return_value={})),
        patch("app.services.wish_purchase_item_field_sync.sync_purchase_item_fields_from_wish_item", return_value={"changed_entry": None, "conflicts": []}),
        patch("app.services.purchase_money_writer.recalc_purchase_money", AsyncMock()),
    ):
        await sync_multi_purchase_from_wish(wish, [p1, p2], db_m)

    assert p1.item_type == "товар" and p2.item_type == "услуга"
    assert p1.assigned_user_id == 55 and p2.assigned_user_id == 55


@pytest.mark.asyncio
async def test_split_purchase_core_copies_item_type_and_vat_fields_when_not_in_stage():
    it_g = _wish_item(
        id=1, item_name="Стул", item_type="товар", quantity=2, total_price=2000,
        final_unit_price=None, final_total=None, planned_quantity=2, planned_unit_price=1000,
        planned_total=2000, match_confirmed=False, contractor_inn=None, vat_rate="Без НДС",
        vat_amount=None, total_with_vat=None, vat_on_top=True, wish_item_id=None,
        contractor_id=None, contractor_name=None,
        accepted_name=None, accepted_quantity=None, accepted_unit=None,
    )
    it_s = SimpleNamespace(**{**it_g.__dict__, "id": 2, "item_name": "Доставка", "item_type": "услуга", "total_price": 500, "planned_total": 500})
    src = SimpleNamespace(
        id=50, subsidy_id=3, wish_id=12, feo_category_id=5, feo_per_item=False,
        item_name="Мебель и доставка", subject="Мебель и доставка", status="work_in_progress",
        assigned_user_id=7, service_note_text="СЗ", service_note_by=2, item_type="mixed",
        contract_form="goods_single", vat_mode="uniform", vat_applicable=False, vat_rate=None,
        vat_exemption_article="п.2 ст.346.11 НК РФ", tz_vat_on_top=True, contract_vat_on_top=True,
        items=[it_g, it_s],
    )
    added, next_id = [], 1000

    async def _flush():
        nonlocal next_id
        for obj in added:
            if getattr(obj, "id", None) is None and hasattr(obj, "parent_purchase_id"):
                next_id += 1
                obj.id = next_id

    db = MagicMock(
        execute=AsyncMock(side_effect=[_make_res([src]), _make_res([]), _make_res([]), MagicMock()]),
        add=added.append, flush=AsyncMock(side_effect=_flush), commit=AsyncMock(), rollback=AsyncMock(),
    )
    user = SimpleNamespace(id=7, role="admin")

    with patch("app.services.purchase_payments.recompute_purchase_payments", AsyncMock()):
        res = await split_purchase_core(
            50, {"groups": [{"column_key": "Товары", "item_ids": [1]}, {"column_key": "Услуги", "item_ids": [2]}]},
            db, user, org_filter_ids=None, admin_roles=("superadmin", "account_owner", "admin"),
        )

    assert res["count"] == 2
    parts = [o for o in added if hasattr(o, "parent_purchase_id")]
    assert [parts[0].item_type, parts[1].item_type] == ["товар", "услуга"]
    for part in parts:
        assert part.contract_form == "goods_single"
        assert part.vat_mode == "uniform"
        assert part.vat_applicable is False and part.vat_rate is None
        assert part.vat_exemption_article == "п.2 ст.346.11 НК РФ"
        assert part.tz_vat_on_top is True and part.contract_vat_on_top is True
