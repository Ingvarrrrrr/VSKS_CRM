"""Тесты для POST /api/purchases/{purchase_id}/append-from-plan и GET /api/subsidies/{subsidy_id}/not-started."""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.auth.jwt import get_current_user
from app.database import get_db
from app.main import app
from app.models.feo_planned_item import FeoPlannedItem
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_comment import PurchaseComment
from app.models.purchase_event import PurchaseEvent
from app.models.purchase_item import PurchaseItem
from app.models.subsidy_approver import SubsidyApprover
from app.models.wish import Wish
from app.models.wish_approval import WishApproval
from app.models.wish_item import WishItem
from app.services.plan_to_wish import PlanToWishItemInput
from app.services.purchase_append_from_plan import append_items_from_plan_to_purchase
from app.services.subsidy_not_started import get_subsidy_not_started
from tests._append_from_plan_fakes import (
    _FakeAsyncSession,
    _async_val,
    _patch_build,
    _seed_base,
)


@pytest.mark.asyncio
async def test_append_to_contracted_purchase_updates_wish_and_triggers_reapproval(monkeypatch):
    """Перенос в 'contracted' закупку: создаёт PurchaseItem/WishItem, пересчитывает сумму, перезапускает согласование."""
    db = _FakeAsyncSession()
    user, approver, subsidy, cat_leaf, fpi = _seed_base(db)

    wish = Wish(
        id=20, org_id=1, title="Заявка на инструмент", status="converted",
        subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, created_by=user.id, approved_by=approver.id,
    )
    wa = WishApproval(
        id=30, wish_id=wish.id, user_id=approver.id, order_num=0,
        role_name="Руководитель", approver_full_name=approver.full_name,
        status="approved", decided_by_user_id=approver.id,
    )
    purchase = Purchase(
        id=300, wish_id=wish.id, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id,
        subject="Электроинструмент", item_name="Электроинструмент",
        status="contracted", approval_status="approved",
        planned_total_price=Decimal("10000.00"), total_nmck=Decimal("10000.00"), nmck=Decimal("10000.00"),
    )
    existing_pi = PurchaseItem(
        id=400, purchase_id=purchase.id, item_name="Дрель", item_type="товар",
        quantity=Decimal("1"), unit="шт", unit_price=Decimal("10000.00"), total_price=Decimal("10000.00"),
        feo_category_id=cat_leaf.id,
    )
    pa = PurchaseApproval(
        id=50, purchase_id=purchase.id, order_num=1, role_name="Финансист",
        approver_full_name=approver.full_name, user_id=approver.id,
        status="approved", decided_by_user_id=approver.id,
    )
    db.add_all([wish, wa, purchase, existing_pi, pa])
    _patch_build(monkeypatch, subsidy, cat_leaf, fpi)

    result = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=purchase.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("2"), item_name=fpi.name)],
        subsidy_id=subsidy.id,
    )

    assert result["purchase_id"] == purchase.id
    assert result["wish_id"] == wish.id
    assert result["added_count"] == 1
    assert result["reapproval_triggered"] is True
    assert result["reapproval_reason"]

    wish_items = db.all_of(WishItem)
    assert len(wish_items) == 1
    wi = wish_items[0]
    assert wi.feo_planned_item_id == fpi.id and wi.feo_category_id == cat_leaf.id and wi.from_plan is True

    added_pi = [pi for pi in db.all_of(PurchaseItem) if pi.id != existing_pi.id][0]
    assert added_pi.wish_item_id == wi.id and added_pi.from_plan is True
    assert purchase.planned_total_price == Decimal("21000.00")
    assert purchase.total_nmck == Decimal("21000.00")

    assert wish.status == "submitted" and wish.approved_by is None
    assert wa.status == "pending" and wa.decided_by_user_id is None
    assert purchase.approval_status == "in_progress"
    assert pa.status == "pending" and pa.decided_by_user_id is None
    assert {"items_appended_from_plan", "approval_restarted"} <= {e.event_type for e in db.all_of(PurchaseEvent)}
    assert "Болгарка УШМ 125" in db.all_of(PurchaseComment)[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("forbidden_status", ["delivered", "paid", "completed", "closed", "cancelled", "split"])
async def test_append_rejects_forbidden_statuses_with_400(forbidden_status):
    """Отказ 400 для поставленных / оплаченных / закрытых / отменённых / split закупок."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    purchase = Purchase(
        id=301, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id,
        subject="Тест", item_name="Тест", status=forbidden_status,
    )
    db.add(purchase)

    with pytest.raises(HTTPException) as exc_info:
        await append_items_from_plan_to_purchase(
            db=db, current_user=user, purchase_id=purchase.id,
            items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"), item_name=fpi.name)],
            subsidy_id=subsidy.id,
        )
    assert exc_info.value.status_code == 400
    assert "Нельзя добавить позиции из плана" in exc_info.value.detail


@pytest.mark.asyncio
async def test_append_rejects_subsidy_mismatch_with_400():
    """Отказ 400 при несовпадении subsidy_id."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    db.add(Purchase(id=302, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="work_in_progress"))

    with pytest.raises(HTTPException) as exc_info:
        await append_items_from_plan_to_purchase(
            db=db, current_user=user, purchase_id=302,
            items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"), item_name=fpi.name)],
            subsidy_id=9999,
        )
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_append_work_in_progress_creates_subsidy_approvals_and_planned_skips_reapproval(monkeypatch):
    """В work_in_progress создаёт цепочку из SubsidyApprover; в planned — без пересогласования."""
    db = _FakeAsyncSession()
    user, approver, subsidy, cat_leaf, fpi = _seed_base(db)
    db.add(SubsidyApprover(
        id=11, subsidy_id=subsidy.id, role_name="Директор",
        full_name=approver.full_name, user_id=approver.id, order_num=1, is_default=True,
    ))
    p_wip = Purchase(id=303, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="work_in_progress")
    p_plan = Purchase(id=304, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="planned")
    db.add_all([p_wip, p_plan])
    _patch_build(monkeypatch, subsidy, cat_leaf, fpi)

    res_wip = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=p_wip.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"), item_name=fpi.name)],
        subsidy_id=subsidy.id,
    )
    assert res_wip["reapproval_triggered"] is True
    assert p_wip.approval_status == "in_progress"
    assert len(db.all_of(PurchaseApproval)) == 1

    res_plan = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=p_plan.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"), item_name=fpi.name)],
        subsidy_id=subsidy.id,
    )
    assert res_plan["reapproval_triggered"] is False
    assert res_plan["reapproval_reason"] is None


@pytest.mark.asyncio
async def test_append_autofills_item_name_without_product_id_real_build():
    """Без item_name и product_id автоподставляет FeoPlannedItem.name и проходит реальный build_items_from_plan."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    purchase = Purchase(id=310, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="plan_schedule")
    db.add(purchase)

    res = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=purchase.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("2"))],
        subsidy_id=subsidy.id,
    )
    assert res["added_count"] == 1
    pis = db.all_of(PurchaseItem)
    assert len(pis) == 1
    assert pis[0].item_name == "Болгарка УШМ 125"
    assert pis[0].quantity == Decimal("2")
    assert pis[0].unit_price == Decimal("5500.00")
    assert pis[0].total_price == Decimal("11000.00")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_qty,bad_up,bad_amt",
    [
        (None, None, Decimal("50000.00")),
        (Decimal("0"), Decimal("1000.00"), Decimal("50000.00")),
        (Decimal("5"), Decimal("0"), Decimal("0")),
        (Decimal("5"), None, None),
        (Decimal("5"), None, Decimal("0")),
    ],
)
async def test_append_rejects_sum_based_or_incomplete_plan_items_with_400(bad_qty, bad_up, bad_amt):
    """Запрет 400 для суммовых позиций без quantity или без цены за единицу в плане ФЭО."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, _fpi = _seed_base(db)
    bad_fpi = FeoPlannedItem(
        id=15995, feo_category_id=cat_leaf.id,
        name="ГСМ / Приобретение билетов",
        quantity=bad_qty, unit="усл. ед.", unit_price=bad_up, amount=bad_amt,
        item_type="услуга", is_active=True, payment_mode="one_time",
    )
    target = Purchase(id=312, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="plan_schedule")
    db.add_all([bad_fpi, target])

    with pytest.raises(HTTPException) as exc_info:
        await append_items_from_plan_to_purchase(
            db=db, current_user=user, purchase_id=target.id,
            items=[PlanToWishItemInput(feo_planned_item_id=15995, quantity=Decimal("1"), unit_price=Decimal("12000.00"))],
            subsidy_id=subsidy.id,
        )
    assert exc_info.value.status_code == 400
    assert "количество и цена за единицу" in exc_info.value.detail


@pytest.mark.asyncio
async def test_append_partial_quantity_and_multiple_items_keeps_remainder_free():
    """Частичный перенос (3 из 10 шт) + несколько позиций за раз; остаток 7 шт свободен для других закупок."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    fpi_ten = FeoPlannedItem(
        id=15997, feo_category_id=cat_leaf.id,
        name="Перфоратор SDS-Plus",
        quantity=Decimal("10"), unit="шт", unit_price=None, amount=Decimal("80000.00"),
        item_type="товар", is_active=True, payment_mode="one_time",
    )
    p1 = Purchase(id=313, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="work_in_progress")
    p2 = Purchase(id=314, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="plan_schedule")
    p3 = Purchase(id=315, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="plan_schedule")
    db.add_all([fpi_ten, p1, p2, p3])

    res1 = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=p1.id,
        items=[
            PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("2")),
            PlanToWishItemInput(feo_planned_item_id=fpi_ten.id, quantity=Decimal("3")),
        ],
        subsidy_id=subsidy.id,
    )
    assert res1["added_count"] == 2
    added_p1 = {pi.feo_planned_item_id: pi for pi in db.all_of(PurchaseItem) if pi.purchase_id == p1.id}
    assert added_p1[fpi.id].item_name == "Болгарка УШМ 125"
    assert added_p1[fpi.id].total_price == Decimal("11000.00")
    assert added_p1[fpi_ten.id].item_name == "Перфоратор SDS-Plus"
    assert added_p1[fpi_ten.id].quantity == Decimal("3")
    assert added_p1[fpi_ten.id].unit_price == Decimal("8000.00")
    assert added_p1[fpi_ten.id].total_price == Decimal("24000.00")
    assert p1.planned_total_price == Decimal("35000.00")

    res2 = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=p2.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi_ten.id, quantity=Decimal("4"))],
        subsidy_id=subsidy.id,
    )
    assert res2["added_count"] == 1
    assert p2.planned_total_price == Decimal("32000.00")

    with pytest.raises(HTTPException) as exc_over:
        await append_items_from_plan_to_purchase(
            db=db, current_user=user, purchase_id=p3.id,
            items=[PlanToWishItemInput(feo_planned_item_id=fpi_ten.id, quantity=Decimal("4"))],
            subsidy_id=subsidy.id,
        )
    assert exc_over.value.status_code == 409
    assert "остаток 3" in exc_over.value.detail


@pytest.mark.asyncio
@pytest.mark.parametrize("contract_type", ["framework_cumulative", "framework_with_amount"])
async def test_append_rejects_framework_head_with_400_and_allows_child(contract_type):
    """Головной рамочный договор отклоняется с 400; дочерний заказ по рамочному — разрешён."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    head = Purchase(
        id=320, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id,
        status="work_in_progress", purchase_contract_type=contract_type, parent_purchase_id=None,
    )
    child = Purchase(
        id=321, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id,
        status="work_in_progress", purchase_contract_type=contract_type, parent_purchase_id=320,
    )
    db.add_all([head, child])

    with pytest.raises(HTTPException) as exc_info:
        await append_items_from_plan_to_purchase(
            db=db, current_user=user, purchase_id=head.id,
            items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"))],
            subsidy_id=subsidy.id,
        )
    assert exc_info.value.status_code == 400
    assert "рамочный договор" in exc_info.value.detail.lower()

    res_child = await append_items_from_plan_to_purchase(
        db=db, current_user=user, purchase_id=child.id,
        items=[PlanToWishItemInput(feo_planned_item_id=fpi.id, quantity=Decimal("1"))],
        subsidy_id=subsidy.id,
    )
    assert res_child["added_count"] == 1


@pytest.mark.asyncio
async def test_subsidy_not_started_returns_residuals_and_planned_without_double_count(monkeypatch):
    """GET /api/subsidies/{id}/not-started: остатки > 0.5 ₽ + закупки 'planned' без двойного счёта."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi1 = _seed_base(db)
    fpi2 = FeoPlannedItem(
        id=502, feo_category_id=101, name="Шуруповёрт", quantity=Decimal("2"),
        unit="шт", unit_price=Decimal("4000.00"), amount=Decimal("8000.00"), is_active=True, payment_mode="one_time",
    )
    fpi3 = FeoPlannedItem(
        id=503, feo_category_id=101, name="Расходник", quantity=Decimal("1"),
        unit="шт", unit_price=Decimal("100.00"), amount=Decimal("100.00"), is_active=True, payment_mode="one_time",
    )
    p_unlinked = Purchase(id=601, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, wish_id=12, subject="Непривязанная", status="planned")
    p_linked = Purchase(id=602, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, wish_id=13, subject="Привязанная", status="planned")
    p_wip = Purchase(id=603, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, subject="В работе", status="work_in_progress")
    p_canc = Purchase(id=604, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, subject="Отмена", status="cancelled")
    p_split = Purchase(id=605, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, subject="Раздел", status="split")
    pi_link = PurchaseItem(
        id=701, purchase_id=602, feo_planned_item_id=fpi1.id, item_name=fpi1.name,
        quantity=Decimal("2"), unit="шт", unit_price=Decimal("5500.00"), total_price=Decimal("11000.00"),
    )
    db.add_all([fpi2, fpi3, p_unlinked, p_linked, p_wip, p_canc, p_split, pi_link])

    monkeypatch.setattr(
        "app.services.subsidy_not_started.planned_item_consumption",
        lambda *_a, **_kw: _async_val({
            501: {"used": 16500.0, "used_qty": 3.0},
            502: {"used": 7000.0, "used_qty": 2.0},
            503: {"used": 99.60, "used_qty": 0.5},
        }),
    )
    monkeypatch.setattr(
        "app.services.subsidy_not_started.load_purchase_amounts",
        lambda _db, pids: _async_val({
            pid: SimpleNamespace(effective=Decimal("50000.00" if pid == 601 else "11000.00"))
            for pid in pids
        }),
    )
    monkeypatch.setattr(
        "app.services.subsidy_not_started.hidden_payroll_category_ids",
        lambda *_a, **_kw: _async_val(set()),
    )

    res = await get_subsidy_not_started(db, user, subsidy.id)
    assert res["planned_items_count"] == 1
    assert res["purchases_count"] == 2
    assert res["items_count"] == 3
    assert res["planned_items"][0]["category_path"] == "Оборудование › Электроинструмент"
    assert res["planned_items"][0]["residual_amount"] == 11000.0
    assert [p["id"] for p in res["not_started_purchases"]] == [601, 602]
    assert res["total_amount"] == 61000.0


@pytest.mark.asyncio
async def test_http_endpoints_smoke_and_auth_check(monkeypatch):
    """HTTP-проверка роутеров: без авторизации 401; quantity<=0/None -> 422; с авторизацией и quantity>0 -> 200."""
    db = _FakeAsyncSession()
    user, _a, subsidy, cat_leaf, fpi = _seed_base(db)
    db.add(Purchase(id=800, subsidy_id=subsidy.id, feo_category_id=cat_leaf.id, status="work_in_progress"))

    monkeypatch.setattr(
        "app.routers.purchase_append_from_plan.append_items_from_plan_to_purchase",
        lambda *, purchase_id, items, **_kw: _async_val({
            "purchase_id": purchase_id, "wish_id": None, "added_count": len(items),
            "reapproval_triggered": True, "reapproval_reason": "test",
        }),
    )
    monkeypatch.setattr(
        "app.routers.subsidy_not_started.get_subsidy_not_started",
        lambda _db, _u, sid: _async_val({
            "subsidy_id": sid, "total_amount": 27500.0, "items_count": 1,
            "planned_items_count": 1, "purchases_count": 0, "planned_items": [], "not_started_purchases": [],
        }),
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        assert (await ac.post("/api/purchases/800/append-from-plan", json={"items": [{"feo_planned_item_id": fpi.id, "quantity": 1}]})).status_code == 401
        assert (await ac.get(f"/api/subsidies/{subsidy.id}/not-started")).status_code == 401

        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: user
        try:
            r_zero = await ac.post("/api/purchases/800/append-from-plan", json={"subsidy_id": subsidy.id, "items": [{"feo_planned_item_id": fpi.id, "quantity": 0}]})
            assert r_zero.status_code == 422
            r_none = await ac.post("/api/purchases/800/append-from-plan", json={"subsidy_id": subsidy.id, "items": [{"feo_planned_item_id": fpi.id, "quantity": None}]})
            assert r_none.status_code == 422
            r_post = await ac.post("/api/purchases/800/append-from-plan", json={"subsidy_id": subsidy.id, "items": [{"feo_planned_item_id": fpi.id, "quantity": 1}]})
            assert r_post.status_code == 200 and r_post.json()["reapproval_triggered"] is True
            r_get = await ac.get(f"/api/subsidies/{subsidy.id}/not-started")
            assert r_get.status_code == 200 and r_get.json()["total_amount"] == 27500.0
        finally:
            app.dependency_overrides.clear()
