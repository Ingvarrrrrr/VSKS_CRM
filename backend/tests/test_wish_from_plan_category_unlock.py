# -*- coding: utf-8 -*-
"""Офлайн unit-тесты на единый источник истины `from_plan` для заявок:

1. Кейс Любарец (заявка №300): позиция с `from_plan=False` + ручная
   привязка к предсуществующей плановой позиции (`auto_created=False`):
   - категория ФЭО разблокирована во всех путях (`patch_wish_item`,
     `patch_wish_execution`, `update_wish`);
   - при смене `feo_category_id` на другую категорию `feo_planned_item_id`
     автоматически сбрасывается в `None` (сама плановая позиция не портится);
2. Автосозданная плановая позиция (`from_plan=False`, `auto_created=True`):
   - при смене `feo_category_id` старая автосозданная плановая позиция
     деактивируется, а в новой категории заводится/подбирается новая;
   - в `patch_wish_execution` даже при передаче прежнего `feo_planned_item_id`
     409 не бросается, а происходит перенос в новую категорию;
3. Позиция реально из Плана закупок (`from_plan=True`):
   - смена категории ФЭО по-прежнему блокируется `422`;
4. `purchase_correction.py::apply_purchase_correction`:
   - ручной выбор предсуществующей плановой позиции (`auto_created=False`)
     НЕ проставляет `pi.from_plan = True` и `wi.from_plan = True`.
"""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.sql.dml import Update as _SqlUpdate

from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.purchase import Purchase
from app.models.purchase_event import PurchaseEvent
from app.models.purchase_item import PurchaseItem
from app.models.wish import Wish


def _make_fake_wish(
    *,
    wish_id=300,
    status="rejected",
    feo_per_item=False,
    feo_category_id=10,
    items=None,
):
    return SimpleNamespace(
        id=wish_id,
        org_id=1,
        subsidy_id=5,
        status=status,
        source=None,
        created_by=10,
        assigned_to=10,
        feo_per_item=feo_per_item,
        feo_category_id=feo_category_id,
        event_id=None,
        contractor_id=None,
        contractor_name=None,
        contract_id=None,
        contract_form=None,
        vat_applicable=False,
        vat_mode="uniform",
        vat_rate=None,
        vat_exemption_article=None,
        tz_vat_on_top=False,
        executor_id=None,
        execution_deadline=None,
        items=items or [],
    )


def _make_fake_wish_item(
    *,
    item_id=1001,
    wish_id=300,
    from_plan=False,
    feo_category_id=10,
    feo_planned_item_id=57149,
):
    return SimpleNamespace(
        id=item_id,
        wish_id=wish_id,
        product_id=None,
        item_name="Товар Любарец",
        item_type="товар",
        quantity=1,
        unit="Штука",
        unit_price=1000,
        total_price=1000,
        extra_attrs={},
        item_form=None,
        country_origin="РФ",
        feo_category_id=feo_category_id,
        feo_planned_item_id=feo_planned_item_id,
        over_plan=False,
        needed_date=None,
        vat_rate=None,
        vat_on_top=None,
        tz_description=None,
        from_plan=from_plan,
        target_column_key=None,
    )


class _EmptyRes:
    def scalars(self):
        return SimpleNamespace(all=lambda: [])

    def all(self):
        return []

    def scalar_one_or_none(self):
        return None


class _FakeWishFlowDB:
    def __init__(self, wish, fpis, cats):
        self.wish = wish
        self.fpis = dict(fpis)
        self.cats = dict(cats)
        self.committed = False
        self.next_fpi_id = 9000

    async def get(self, model, id_):
        if model is FeoPlannedItem:
            return self.fpis.get(id_)
        if model is FeoCategory:
            return self.cats.get(id_)
        if model is Wish and id_ == self.wish.id:
            return self.wish
        return None

    async def execute(self, stmt):
        if isinstance(stmt, _SqlUpdate):
            return _EmptyRes()
        return _EmptyRes()

    def add(self, obj):
        if getattr(obj, "name", None) and getattr(obj, "feo_category_id", None):
            obj.id = self.next_fpi_id
            self.next_fpi_id += 1
            self.fpis[obj.id] = obj

    async def flush(self):
        return None

    async def commit(self):
        self.committed = True

    async def refresh(self, obj):
        return None


def _patch_autoassign_and_guards(monkeypatch, *, new_fpi_id=7777):
    from app.services import feo_history, payroll_category_guard, plan_autoassign, wish_access, wish_tz_warnings

    async def _noop(*args, **kwargs):
        return None

    async def _empty_list(*args, **kwargs):
        return []

    async def _allow_write(*args, **kwargs):
        return None

    async def _ok_key(*args, **kwargs):
        return True

    async def _fake_auto(items, fallback_cat, db, **kwargs):
        for it in items:
            fpi = SimpleNamespace(
                id=new_fpi_id,
                feo_category_id=fallback_cat or it.feo_category_id,
                name=it.item_name,
                auto_created=True,
                is_active=True,
                quantity=1,
                unit_price=1000,
                amount=1000,
                is_composite=False,
            )
            db.fpis[new_fpi_id] = fpi
            it.feo_planned_item_id = new_fpi_id

    monkeypatch.setattr(payroll_category_guard, "assert_no_goods_in_payroll", _noop)
    monkeypatch.setattr(feo_history, "record_updated", _noop)
    monkeypatch.setattr(feo_history, "record_created", _noop)
    monkeypatch.setattr(plan_autoassign, "auto_assign_planned_items", _fake_auto)
    monkeypatch.setattr(wish_access, "ensure_wish_read_access", _allow_write)
    monkeypatch.setattr(wish_access, "ensure_wish_write_access", _allow_write)
    monkeypatch.setattr(wish_tz_warnings, "wish_tz_over_plan_warnings", _empty_list)


def test_patch_wish_item_lubarets_and_auto_and_from_plan(monkeypatch):
    from app.routers import wish_items as wi_router
    from app.routers import wishes as wishes_core
    from app.schemas.wishes import WishItemPatch

    cat_a = SimpleNamespace(id=10, parent_id=None, name="Кат A", subsidy_id=5)
    cat_b = SimpleNamespace(id=20, parent_id=None, name="Кат B", subsidy_id=5)
    fpi_manual = SimpleNamespace(id=57149, feo_category_id=10, name="Ручной план", auto_created=False, is_active=True)
    fpi_auto = SimpleNamespace(id=501, feo_category_id=10, name="Авто план", auto_created=True, is_active=True)

    wi_lubarets = _make_fake_wish_item(item_id=1, from_plan=False, feo_category_id=10, feo_planned_item_id=57149)
    wi_auto = _make_fake_wish_item(item_id=2, from_plan=False, feo_category_id=10, feo_planned_item_id=501)
    wi_from_plan = _make_fake_wish_item(item_id=3, from_plan=True, feo_category_id=10, feo_planned_item_id=57149)

    wish = _make_fake_wish(status="draft", feo_per_item=True, items=[wi_lubarets, wi_auto, wi_from_plan])
    db = _FakeWishFlowDB(wish, {57149: fpi_manual, 501: fpi_auto}, {10: cat_a, 20: cat_b})
    user = SimpleNamespace(id=10, role="employee", org_id=1)

    _patch_autoassign_and_guards(monkeypatch, new_fpi_id=8888)
    monkeypatch.setattr(wishes_core, "_load_wish", lambda wid, _db: asyncio.sleep(0, result=wish))
    monkeypatch.setattr(wishes_core, "_is_saas", lambda u: False)

    # 1) Любарец (from_plan=False, auto_created=False): смена разрешена, плановая позиция отвязана
    res1 = asyncio.run(wi_router.patch_wish_item(300, 1, WishItemPatch(feo_category_id=20), db=db, current_user=user))
    assert res1["feo_category_id"] == 20
    assert wi_lubarets.feo_category_id == 20
    assert wi_lubarets.feo_planned_item_id is None
    assert fpi_manual.is_active is True

    # 2) Автосозданная (from_plan=False, auto_created=True): переносится в новую категорию
    res2 = asyncio.run(wi_router.patch_wish_item(300, 2, WishItemPatch(feo_category_id=20), db=db, current_user=user))
    assert res2["feo_category_id"] == 20
    assert fpi_auto.is_active is False
    assert wi_auto.feo_planned_item_id == 8888

    # 3) Из плана (from_plan=True): 422
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wi_router.patch_wish_item(300, 3, WishItemPatch(feo_category_id=20), db=db, current_user=user))
    assert exc.value.status_code == 422
    assert wi_from_plan.feo_category_id == 10
    assert wi_from_plan.feo_planned_item_id == 57149


def test_patch_wish_execution_lubarets_and_auto_and_from_plan(monkeypatch):
    from app.routers import wish_transitions as wt
    from app.routers import wishes as wishes_core
    from app.schemas.wishes import WishExecutionPatch, WishItemFeoPatch

    cat_a = SimpleNamespace(id=10, parent_id=None, name="Кат A", subsidy_id=5)
    cat_b = SimpleNamespace(id=20, parent_id=None, name="Кат B", subsidy_id=5)
    fpi_manual = SimpleNamespace(id=57149, feo_category_id=10, name="Ручной план", auto_created=False, is_active=True)
    fpi_auto = SimpleNamespace(id=501, feo_category_id=10, name="Авто план", auto_created=True, is_active=True)

    wi_lubarets = _make_fake_wish_item(item_id=1, from_plan=False, feo_category_id=10, feo_planned_item_id=57149)
    wi_auto = _make_fake_wish_item(item_id=2, from_plan=False, feo_category_id=10, feo_planned_item_id=501)
    wi_from_plan = _make_fake_wish_item(item_id=3, from_plan=True, feo_category_id=10, feo_planned_item_id=57149)

    wish = _make_fake_wish(status="submitted", feo_per_item=True, items=[wi_lubarets, wi_auto, wi_from_plan])
    db = _FakeWishFlowDB(wish, {57149: fpi_manual, 501: fpi_auto}, {10: cat_a, 20: cat_b})
    manager = SimpleNamespace(id=1, role="manager", org_id=1)

    _patch_autoassign_and_guards(monkeypatch, new_fpi_id=8889)
    monkeypatch.setattr(wishes_core, "_load_wish", lambda wid, _db: asyncio.sleep(0, result=wish))
    monkeypatch.setattr(wishes_core, "_is_saas", lambda u: False)
    monkeypatch.setattr(wishes_core, "_enrich", lambda w: SimpleNamespace(plan_transfer_warnings=[]))

    async def _ok_key(*args, **kwargs):
        return True

    monkeypatch.setattr(wt, "has_org_key", _ok_key)

    # 1) Согласующий меняет категорию позиции Любарец (57149) и автосозданной (501, передан в payload как сохраняет фронт)
    body = WishExecutionPatch(
        items=[
            WishItemFeoPatch(id=1, feo_category_id=20, feo_planned_item_id=57149),
            WishItemFeoPatch(id=2, feo_category_id=20, feo_planned_item_id=501),
        ]
    )
    asyncio.run(wt.patch_wish_execution(300, body, db=db, current_user=manager))
    assert wi_lubarets.feo_category_id == 20
    assert wi_lubarets.feo_planned_item_id is None
    assert fpi_manual.is_active is True
    assert wi_auto.feo_category_id == 20
    assert fpi_auto.is_active is False
    assert wi_auto.feo_planned_item_id == 8889

    # 2) Позиция с from_plan=True по-прежнему даёт 422
    body_locked = WishExecutionPatch(
        items=[WishItemFeoPatch(id=3, feo_category_id=20, feo_planned_item_id=57149)]
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wt.patch_wish_execution(300, body_locked, db=db, current_user=manager))
    assert exc.value.status_code == 422


def test_update_wish_rejected_lubarets_and_auto_and_from_plan(monkeypatch):
    from app.routers import wishes as wishes_core
    from app.schemas.wishes import WishUpdate
    from app.services import subsidy_draft_guard

    cat_a = SimpleNamespace(
        id=10, parent_id=None, name="Кат A", subsidy_id=5,
        plan_source=None, planned_quantity=None, planned_amount=None, manual_plan_amount=None,
    )
    cat_b = SimpleNamespace(
        id=20, parent_id=None, name="Кат B", subsidy_id=5,
        plan_source=None, planned_quantity=None, planned_amount=None, manual_plan_amount=None,
    )
    fpi_manual = SimpleNamespace(
        id=57149, feo_category_id=10, name="Ручной план", auto_created=False, is_active=True,
        quantity=10, unit_price=1000, amount=10000, is_composite=False,
    )
    fpi_auto = SimpleNamespace(
        id=501, feo_category_id=10, name="Авто план", auto_created=True, is_active=True,
        quantity=1, unit_price=1000, amount=1000, is_composite=False,
    )

    wi_lubarets = _make_fake_wish_item(item_id=1, from_plan=False, feo_category_id=10, feo_planned_item_id=57149)
    wi_auto = _make_fake_wish_item(item_id=2, from_plan=False, feo_category_id=10, feo_planned_item_id=501)
    wi_from_plan = _make_fake_wish_item(item_id=3, from_plan=True, feo_category_id=10, feo_planned_item_id=57149)

    wish = _make_fake_wish(status="rejected", feo_per_item=False, feo_category_id=10, items=[wi_lubarets, wi_auto])
    db = _FakeWishFlowDB(wish, {57149: fpi_manual, 501: fpi_auto}, {10: cat_a, 20: cat_b})
    author = SimpleNamespace(id=10, role="employee", org_id=1)

    _patch_autoassign_and_guards(monkeypatch, new_fpi_id=8890)
    monkeypatch.setattr(wishes_core, "_load_wish", lambda wid, _db: asyncio.sleep(0, result=wish))
    monkeypatch.setattr(wishes_core, "_is_saas", lambda u: False)
    monkeypatch.setattr(wishes_core, "_enrich", lambda w: SimpleNamespace(plan_transfer_warnings=[]))
    monkeypatch.setattr(wishes_core, "_wish_locked_descr", lambda wid, _db: asyncio.sleep(0, result=None))
    monkeypatch.setattr(subsidy_draft_guard, "assert_subsidy_approved_for_binding", lambda _db, sid: asyncio.sleep(0))

    # 1) Смена шапки в rejected-заявке Любарец (10 -> 20): wi_lubarets отвязывает 57149, wi_auto переносит 501
    body = WishUpdate(
        feo_category_id=20,
        feo_per_item=False,
        items=[
            {"id": 1, "item_name": "Товар Любарец", "quantity": 1, "unit_price": 1000, "total_price": 1000, "feo_category_id": 20, "feo_planned_item_id": 57149, "from_plan": False},
            {"id": 2, "item_name": "Авто товар", "quantity": 1, "unit_price": 1000, "total_price": 1000, "feo_category_id": 20, "feo_planned_item_id": 501, "from_plan": False},
        ],
    )
    asyncio.run(wishes_core.update_wish(300, body, db=db, current_user=author))
    assert wi_lubarets.feo_category_id == 20
    assert wi_lubarets.feo_planned_item_id is None
    assert fpi_manual.is_active is True
    assert wi_auto.feo_category_id == 20
    assert fpi_auto.is_active is False
    assert wi_auto.feo_planned_item_id == 8890

    # 2) Позиция from_plan=True при смене категории -> 422
    wish_fp = _make_fake_wish(wish_id=301, status="rejected", feo_per_item=True, feo_category_id=None, items=[wi_from_plan])
    db_fp = _FakeWishFlowDB(wish_fp, {57149: fpi_manual}, {10: cat_a, 20: cat_b})
    monkeypatch.setattr(wishes_core, "_load_wish", lambda wid, _db: asyncio.sleep(0, result=wish_fp))
    body_fp = WishUpdate(
        feo_per_item=True,
        items=[
            {"id": 3, "item_name": "Из плана", "quantity": 1, "unit_price": 1000, "total_price": 1000, "feo_category_id": 20, "feo_planned_item_id": 57149, "from_plan": True},
        ],
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(wishes_core.update_wish(301, body_fp, db=db_fp, current_user=author))
    assert exc.value.status_code == 422


def test_purchase_correction_manual_planned_item_does_not_set_from_plan(monkeypatch):
    """Ручная привязка существующей плановой позиции (auto_created=False) в
    корректировке закупки НЕ должна выставлять pi.from_plan=True и wi.from_plan=True."""
    from app.routers import purchase_correction as pc
    from app.services import feo_history, purchase_correction_service as pcs

    cat_a = SimpleNamespace(id=10, parent_id=None, name="4.1", subsidy_id=5, planned_quantity=None, planned_amount=None)
    fpi_human = SimpleNamespace(id=57149, feo_category_id=10, name="Ручная строка плана", auto_created=False, is_active=True)

    purchase = SimpleNamespace(
        id=4895, registry_number="РЕЕ-2026-04895", status="contracted", approval_status="approved",
        subsidy_id=5, feo_category_id=10, feo_per_item=False, event_id=None, wish_id=300,
        assigned_user_id=7, service_note_to_user_id=None, service_note_by=None,
    )
    pi = SimpleNamespace(
        id=902, purchase_id=4895, wish_item_id=802, item_name="Товар",
        quantity=1, unit="Штука", total_price=1000, item_type="Товар",
        feo_category_id=10, feo_planned_item_id=None, from_plan=False, over_plan=False,
    )
    wish = SimpleNamespace(id=300, feo_category_id=10, feo_per_item=False, event_id=None)
    wi = SimpleNamespace(id=802, wish_id=300, feo_category_id=10, feo_planned_item_id=None, from_plan=False, over_plan=False)
    user = SimpleNamespace(id=7, role="manager", org_id=1, full_name="Цыганов И.И.", username="tsyganov")

    events_store: list[PurchaseEvent] = []

    class _Res:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return SimpleNamespace(all=lambda: self._rows)

        def all(self):
            return self._rows

        def scalar_one_or_none(self):
            return self._rows[0] if self._rows else None

    class _DB:
        async def get(self, model, id_):
            if model is Purchase and id_ == 4895:
                return purchase
            if model is FeoCategory and id_ == 10:
                return cat_a
            if model is FeoPlannedItem and id_ == 57149:
                return fpi_human
            if model is Wish and id_ == 300:
                return wish
            return None

        async def execute(self, stmt):
            if isinstance(stmt, _SqlUpdate):
                return _Res([])
            text = str(stmt)
            if "FROM purchase_items" in text and "JOIN purchases" not in text:
                return _Res([pi])
            if "FROM wish_items" in text and "JOIN wishes" not in text:
                return _Res([wi])
            if "FROM feo_categories" in text:
                return _Res([cat_a])
            if "FROM feo_planned_items" in text:
                if text.startswith("SELECT feo_planned_items.id, feo_planned_items.name"):
                    return _Res([(fpi_human.id, fpi_human.name)])
                return _Res([])
            if "FROM purchase_events" in text:
                return _Res(list(events_store))
            if "FROM users" in text:
                return _Res([(7, "Цыганов И.И.", "tsyganov")])
            return _Res([])

        def add(self, obj):
            if isinstance(obj, PurchaseEvent):
                obj.id = len(events_store) + 1
                obj.created_at = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
                events_store.append(obj)

        async def flush(self):
            return None

        async def commit(self):
            return None

    async def _noop(*args, **kwargs):
        return None

    async def _ok_key(*args, **kwargs):
        return True

    async def _no_excess(*args, **kwargs):
        return [], [], []

    monkeypatch.setattr(pcs, "ensure_purchase_visible", _noop)
    monkeypatch.setattr(pcs, "has_org_key", _ok_key)
    monkeypatch.setattr(pc, "assert_no_goods_in_payroll", _noop)
    monkeypatch.setattr(pc, "check_correction_excess", _no_excess)
    monkeypatch.setattr(feo_history, "record_updated", _noop)
    monkeypatch.setattr(feo_history, "record_created", _noop)

    body = pc.PurchaseCorrectionIn(
        feo_category_id=10,
        feo_per_item=False,
        comment="Ручная привязка плановой позиции",
        items=[pc.PurchaseItemCorrectionIn(id=902, feo_category_id=10, feo_planned_item_id=57149)],
    )
    asyncio.run(pc.apply_purchase_correction(4895, body, db=_DB(), current_user=user))

    assert pi.feo_planned_item_id == 57149
    assert pi.from_plan is False
    assert wi.feo_planned_item_id == 57149
    assert wi.from_plan is False
