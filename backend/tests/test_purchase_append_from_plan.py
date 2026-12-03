"""Тесты для POST /api/purchases/{purchase_id}/append-from-plan и GET /api/subsidies/{subsidy_id}/not-started."""
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.auth.jwt import get_current_user
from app.database import get_db
from app.main import app
from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_comment import PurchaseComment
from app.models.purchase_event import PurchaseEvent
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy
from app.models.subsidy_approver import SubsidyApprover
from app.models.task import Task
from app.models.user import User
from app.models.wish import Wish
from app.models.wish_approval import WishApproval
from app.models.wish_item import WishItem
from app.services.plan_to_wish import PlanToWishItemInput
from app.services.purchase_append_from_plan import append_items_from_plan_to_purchase
from app.services.subsidy_not_started import get_subsidy_not_started


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def one(self):
        return self._rows[0]

    def scalar(self):
        if not self._rows:
            return None
        row = self._rows[0]
        return row[0] if isinstance(row, tuple) else row

    def scalar_one_or_none(self):
        return self.scalar()


class _FakeAsyncSession:
    """In-memory AsyncSession для прогона реальных сервисов без внешней БД."""

    def __init__(self):
        self._store: dict[type, dict[int, object]] = {}
        self._seq: dict[type, int] = {}

    def add(self, obj):
        cls = type(obj)
        self._store.setdefault(cls, {})
        if getattr(obj, "id", None) is None:
            nxt = self._seq.get(cls, 0) + 1
            self._seq[cls] = nxt
            obj.id = nxt
        self._store[cls][obj.id] = obj

    def add_all(self, objs):
        for o in objs:
            self.add(o)

    async def flush(self):
        pass

    async def commit(self):
        pass

    async def refresh(self, obj):
        return obj

    async def delete(self, obj):
        cls = type(obj)
        if cls in self._store and getattr(obj, "id", None) in self._store[cls]:
            del self._store[cls][obj.id]

    def all_of(self, cls) -> list:
        return list(self._store.get(cls, {}).values())

    async def get(self, model, ident):
        return self._store.get(model, {}).get(ident) if ident is not None else None

    async def execute(self, stmt):
        descs = getattr(stmt, "column_descriptions", []) or []
        entities = [d.get("entity") for d in descs if d.get("entity") is not None]
        sql_text = str(stmt)
        params = stmt.compile().params

        if entities == [Purchase]:
            rows = self.all_of(Purchase)
            for k, v in params.items():
                if "subsidy_id" in k:
                    rows = [r for r in rows if r.subsidy_id == v]
                elif "status" in k:
                    rows = [r for r in rows if r.status == v]
            if "stopped_at IS NULL" in sql_text:
                rows = [r for r in rows if r.stopped_at is None]
            return _FakeResult(rows)

        if entities == [PurchaseItem]:
            items = self.all_of(PurchaseItem)
            pid_vals = [v for k, v in params.items() if "purchase_id" in k]
            if pid_vals:
                target = pid_vals[0]
                items = [
                    pi for pi in items
                    if (pi.purchase_id in target if isinstance(target, (list, tuple, set)) else pi.purchase_id == target)
                ]
            return _FakeResult(items)

        if entities == [WishItem]:
            items = self.all_of(WishItem)
            wid_vals = [v for k, v in params.items() if "wish_id" in k]
            if wid_vals:
                items = [wi for wi in items if wi.wish_id == wid_vals[0]]
            return _FakeResult(items)

        if entities == [PurchaseApproval]:
            rows = self.all_of(PurchaseApproval)
            pid_vals = [v for k, v in params.items() if "purchase_id" in k]
            if pid_vals:
                rows = [r for r in rows if r.purchase_id == pid_vals[0]]
            return _FakeResult(sorted(rows, key=lambda r: r.order_num))

        if entities == [WishApproval]:
            rows = self.all_of(WishApproval)
            wid_vals = [v for k, v in params.items() if "wish_id" in k]
            if wid_vals:
                rows = [r for r in rows if r.wish_id == wid_vals[0]]
            return _FakeResult(sorted(rows, key=lambda r: r.order_num))

        if entities == [SubsidyApprover]:
            rows = [r for r in self.all_of(SubsidyApprover) if getattr(r, "is_default", True)]
            sid_vals = [v for k, v in params.items() if "subsidy_id" in k]
            if sid_vals:
                rows = [r for r in rows if r.subsidy_id == sid_vals[0]]
            return _FakeResult(sorted(rows, key=lambda r: r.order_num))

        if entities == [FeoCategory]:
            rows = self.all_of(FeoCategory)
            sid_vals = [v for k, v in params.items() if "subsidy_id" in k]
            if sid_vals:
                rows = [r for r in rows if r.subsidy_id == sid_vals[0]]
            return _FakeResult(rows)

        if entities == [FeoPlannedItem]:
            return _FakeResult([r for r in self.all_of(FeoPlannedItem) if getattr(r, "is_active", True)])

        if entities == [User]:
            return _FakeResult(self.all_of(User))

        if "FROM purchase_items" in sql_text and "count(" in sql_text.lower():
            pid = next((v for k, v in params.items() if "purchase_id" in k), None)
            pis = [pi for pi in self.all_of(PurchaseItem) if pi.purchase_id == pid]
            total = sum((Decimal(str(pi.total_price or 0)) for pi in pis), Decimal("0"))
            return _FakeResult([(len(pis), total)])

        if "FROM contract_items" in sql_text and "count(" in sql_text.lower():
            return _FakeResult([(0, Decimal("0"))])

        if "FROM feo_categories" in sql_text and "is_payroll" in sql_text:
            return _FakeResult([
                SimpleNamespace(id=c.id, parent_id=c.parent_id, is_payroll=bool(getattr(c, "is_payroll", False)))
                for c in self.all_of(FeoCategory)
            ])

        if "purchase_items.feo_planned_item_id" in sql_text and "purchase_items.total_price" in sql_text:
            pids, fpi_ids = set(), set()
            for k, v in params.items():
                if "purchase_id" in k:
                    pids.update(v if isinstance(v, (list, tuple, set)) else [v])
                if "feo_planned_item_id" in k:
                    fpi_ids.update(v if isinstance(v, (list, tuple, set)) else [v])
            return _FakeResult([
                (pi.feo_planned_item_id, pi.total_price)
                for pi in self.all_of(PurchaseItem)
                if pi.purchase_id in pids and pi.feo_planned_item_id in fpi_ids
            ])

        return _FakeResult([])


def _seed_base(db: _FakeAsyncSession):
    user = User(id=1, username="admin", full_name="Админ Тестовый", role="superadmin", org_id=1)
    approver = User(id=2, username="approver1", full_name="Согласующий Первый", role="manager", org_id=1)
    subsidy = Subsidy(id=10, name="Субсидия Тест", year=2026, budget=1000000, status="approved", org_id=1)
    cat_root = FeoCategory(id=100, subsidy_id=10, parent_id=None, level=1, name="Оборудование", is_payroll=False)
    cat_leaf = FeoCategory(id=101, subsidy_id=10, parent_id=100, level=2, name="Электроинструмент", is_payroll=False)
    fpi = FeoPlannedItem(
        id=501, feo_category_id=101, name="Болгарка УШМ 125",
        quantity=Decimal("5"), unit="шт", unit_price=Decimal("5500.00"), amount=Decimal("27500.00"),
        is_active=True, payment_mode="one_time",
    )
    db.add_all([user, approver, subsidy, cat_root, cat_leaf, fpi])
    return user, approver, subsidy, cat_leaf, fpi


def _patch_build(monkeypatch, subsidy, cat_leaf, fpi, unit_price="5500.00"):
    async def _fake_build(_db, _sid, items):
        assert _sid == subsidy.id
        qty = items[0].quantity
        up = Decimal(unit_price)
        return (
            [{
                "product_id": None, "item_name": fpi.name, "item_type": "товар",
                "quantity": qty, "unit": "шт", "unit_price": up, "total_price": up * qty,
                "feo_category_id": cat_leaf.id, "feo_planned_item_id": fpi.id, "from_plan": True,
            }],
            [], {cat_leaf.id}, subsidy,
        )
    monkeypatch.setattr("app.services.purchase_append_from_plan.build_items_from_plan", _fake_build)


async def _async_val(val):
    return val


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
    """HTTP-проверка роутеров: без авторизации 401, с зависимостями — 200 по обоим путям."""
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
            r_post = await ac.post("/api/purchases/800/append-from-plan", json={"subsidy_id": subsidy.id, "items": [{"feo_planned_item_id": fpi.id, "quantity": 2}]})
            assert r_post.status_code == 200 and r_post.json()["reapproval_triggered"] is True
            r_get = await ac.get(f"/api/subsidies/{subsidy.id}/not-started")
            assert r_get.status_code == 200 and r_get.json()["total_amount"] == 27500.0
        finally:
            app.dependency_overrides.clear()
