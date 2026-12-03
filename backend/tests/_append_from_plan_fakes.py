"""In-memory fake AsyncSession и базовые сиды для tests/test_purchase_append_from_plan.py."""
from decimal import Decimal
from types import SimpleNamespace

from app.models.feo_category import FeoCategory
from app.models.feo_planned_item import FeoPlannedItem
from app.models.product import Product
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_item import PurchaseItem
from app.models.subsidy import Subsidy
from app.models.subsidy_approver import SubsidyApprover
from app.models.user import User
from app.models.wish_approval import WishApproval
from app.models.wish_item import WishItem


def _extract_param_set(params: dict, field_substr: str) -> set:
    out: set = set()
    for k, v in params.items():
        if field_substr in k:
            if isinstance(v, (list, tuple, set)):
                out.update(v)
            elif v is not None:
                out.add(v)
    return out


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

        if entities == [Subsidy]:
            sids = _extract_param_set(params, "id")
            rows = [s for s in self.all_of(Subsidy) if not sids or s.id in sids]
            return _FakeResult(rows)

        if entities == [FeoPlannedItem, FeoCategory]:
            fpi_ids = _extract_param_set(params, "id")
            cats_by_id = {c.id: c for c in self.all_of(FeoCategory)}
            rows = [
                (fpi, cats_by_id[fpi.feo_category_id])
                for fpi in self.all_of(FeoPlannedItem)
                if fpi.feo_category_id in cats_by_id and (not fpi_ids or fpi.id in fpi_ids)
            ]
            return _FakeResult(rows)

        if entities == [Product]:
            pids = _extract_param_set(params, "id")
            return _FakeResult([p for p in self.all_of(Product) if not pids or p.id in pids])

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
            pids = _extract_param_set(params, "purchase_id")
            if pids:
                items = [pi for pi in items if pi.purchase_id in pids]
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
            if len(descs) == 1 and descs[0].get("name") == "id":
                fpi_ids = _extract_param_set(params, "id")
                rows = [
                    r.id for r in self.all_of(FeoPlannedItem)
                    if (not fpi_ids or r.id in fpi_ids)
                    and ("is_composite IS true" not in sql_text or getattr(r, "is_composite", False))
                ]
                return _FakeResult(rows)
            if len(descs) == 2 and descs[0].get("name") == "feo_category_id":
                return _FakeResult([])
            return _FakeResult([r for r in self.all_of(FeoPlannedItem) if getattr(r, "is_active", True)])

        if entities == [User]:
            return _FakeResult(self.all_of(User))

        if "AS used" in sql_text and "AS used_qty" in sql_text:
            from app.routers.purchase_budget import PLANNED_STATUSES

            fpi_filter = _extract_param_set(params, "feo_planned_item_id")
            active_pids = {
                p.id for p in self.all_of(Purchase)
                if p.status in PLANNED_STATUSES and p.stopped_at is None
            }
            grouped: dict[int, tuple[Decimal, Decimal]] = {}
            for pi in self.all_of(PurchaseItem):
                if pi.purchase_id not in active_pids:
                    continue
                if fpi_filter and pi.feo_planned_item_id not in fpi_filter:
                    continue
                prev_u, prev_q = grouped.get(pi.feo_planned_item_id, (Decimal("0"), Decimal("0")))
                grouped[pi.feo_planned_item_id] = (
                    prev_u + Decimal(str(pi.total_price or 0)),
                    prev_q + Decimal(str(pi.quantity or 0)),
                )
            return _FakeResult([
                SimpleNamespace(feo_planned_item_id=fid, used=u, used_qty=uq)
                for fid, (u, uq) in grouped.items()
            ])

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
            pids = _extract_param_set(params, "purchase_id")
            fpi_ids = _extract_param_set(params, "feo_planned_item_id")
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
                "product_id": None, "item_name": items[0].item_name or fpi.name, "item_type": "товар",
                "quantity": qty, "unit": "шт", "unit_price": up, "total_price": up * qty,
                "feo_category_id": cat_leaf.id, "feo_planned_item_id": fpi.id, "from_plan": True,
            }],
            [], {cat_leaf.id}, subsidy,
        )
    monkeypatch.setattr("app.services.purchase_append_from_plan.build_items_from_plan", _fake_build)


async def _async_val(val):
    return val
