"""Регрессионные тесты прав account_owner на откат статуса, удаление закупки
и удаление чека (кейс авансового отчёта 4958 в статусе delivered).

Проверяет без зависимости от внешнего Docker Postgres (in-memory SQLite + AsyncSession
или лёгкий адаптер) следующие сценарии:
  1. account_owner откатывает статус авансового отчёта из delivered → wishes / contracted (200, PurchaseOutFull).
  2. account_owner удаляет авансовый отчёт в статусе delivered с чеками, позициями,
     delivery_items, wish.purchase_id, bank_payments.matched_purchase_id и payments (200, без FK-ошибок).
  3. Обычный employee НЕ получает прав на откат статуса из delivered или удаление чужой закупки (403/422).
  4. account_owner может удалить чек в авансовом отчёте в статусе delivered (200).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import re
import sqlite3
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY, JSONB as PG_JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(PG_JSONB, "sqlite")
def _compile_jsonb_sqlite(element, compiler, **kw):
    return "JSON"


@compiles(PG_ARRAY, "sqlite")
def _compile_array_sqlite(element, compiler, **kw):
    return "JSON"

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.bank_statement import BankPayment, BankStatementImport
from app.models.budget_history import BudgetHistory
from app.models.contract import Contract
from app.models.contract_item import ContractItem
from app.models.contractor import Contractor
from app.models.delivery_item import DeliveryItem
from app.models.feo_category import FeoCategory
from app.models.organization import Organization
from app.models.payment import Payment
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_event import PurchaseEvent, PurchaseMember
from app.models.purchase_file import PurchaseFile
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt
from app.models.subsidy import Subsidy
from app.models.task import Task
from app.models.user import User
from app.models.vehicle_repair import VehicleRepair
from app.models.wish import Wish
from app.models.wish_approval import WishApproval
from app.models.wish_item import WishItem
from app.models.wish_member import WishMember
from app.routers import purchase_ops as purchase_ops_router
from app.routers import purchase_receipts as purchase_receipts_router
from app.routers import purchase_transitions as purchase_transitions_router
from app.routers import purchases as purchases_router


def _make_user(uid: int, role: str, org_id: int = 1) -> User:
    u = MagicMock(spec=User)
    u.id = uid
    u.role = role
    u.org_id = org_id
    u.username = f"{role}_{uid}"
    u.full_name = f"User {uid}"
    u._contour_org_ids = [org_id]
    u._uoa_org_ids = []
    u._active_org_ids = [org_id]
    u._all_orgs_access_org_ids = []
    u._managed_org_ids = []
    return u


def _build_sqlite_tables(conn) -> None:
    """Создаёт полную схему таблиц для реального AsyncSession SQLite (FK ON)."""
    import app.models  # noqa: F401
    from app.database import Base

    conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(bind=conn)


class _SyncAsyncSession:
    """Адаптер синхронной SQLAlchemy Session под async-интерфейс AsyncSession."""

    def __init__(self, session):
        self._s = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if exc_type:
            self._s.rollback()
        self._s.close()

    def add(self, instance, _warn=True):
        return self._s.add(instance, _warn=_warn)

    def add_all(self, instances):
        return self._s.add_all(instances)

    async def get(self, entity, ident, **kw):
        return self._s.get(entity, ident, **kw)

    async def execute(self, statement, params=None, **kw):
        return self._s.execute(statement, params, **kw)

    async def scalar(self, statement, params=None, **kw):
        return self._s.scalar(statement, params, **kw)

    async def scalars(self, statement, params=None, **kw):
        return self._s.scalars(statement, params, **kw)

    async def flush(self, objects=None):
        self._s.flush(objects)

    async def commit(self):
        self._s.commit()

    async def rollback(self):
        self._s.rollback()

    async def refresh(self, instance, attribute_names=None, with_for_update=None):
        self._s.refresh(instance, attribute_names=attribute_names, with_for_update=with_for_update)

    async def delete(self, instance):
        self._s.delete(instance)

    async def close(self):
        self._s.close()

    def __getattr__(self, item):
        return getattr(self._s, item)


class _SyncAsyncEngine:
    def __init__(self, sync_engine):
        self._sync_engine = sync_engine

    async def dispose(self):
        self._sync_engine.dispose()


async def _make_async_sqlite_session():
    """Создаёт AsyncSession поверх in-memory SQLite (aiosqlite) либо синхронный fallback."""
    try:
        import aiosqlite  # noqa: F401
        engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

        @event.listens_for(engine.sync_engine, "connect")
        def _set_fk(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        async with engine.begin() as conn:
            await conn.run_sync(_build_sqlite_tables)
        Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        return engine, Session
    except ModuleNotFoundError:
        sync_engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            echo=False,
        )

        @event.listens_for(sync_engine, "connect")
        def _set_fk_sync(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        @event.listens_for(sync_engine, "before_cursor_execute", retval=True)
        def _sanitize_pg_ddl(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("CREATE "):
                statement = re.sub(r"::[a-zA-Z0-9_\[\]]+", "", statement)
                statement = re.sub(r"\bnow\(\)", "CURRENT_TIMESTAMP", statement, flags=re.IGNORECASE)
            return statement, parameters

        with sync_engine.begin() as conn:
            _build_sqlite_tables(conn)
        sync_maker = sessionmaker(bind=sync_engine, expire_on_commit=False)

        def _session_factory():
            return _SyncAsyncSession(sync_maker())

        return _SyncAsyncEngine(sync_engine), _session_factory


def _make_client(Session, user, *routers) -> TestClient:
    async def _override_db():
        async with Session() as s:
            yield s

    app = FastAPI()
    for r in routers:
        app.include_router(r)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def _seed_4958_sync(session_maker):
    import asyncio

    async def _seed():
        async with session_maker() as db:
            db.add(Organization(id=1, name="ВСКС"))
            db.add(User(id=5, username="tsyganov", full_name="Цыганов", password_hash="x", role="account_owner", org_id=1))
            db.add(User(id=99, username="emp99", full_name="Сотрудник", password_hash="x", role="employee", org_id=1))
            db.add(Subsidy(id=10, name="Субсидия", year=2026, org_id=1, budget=Decimal("100000"), status="approved"))
            p = Purchase(
                id=4958,
                subsidy_id=10,
                status="delivered",
                purchase_method="advance",
                subject="Авансовый отчёт 4958",
                assigned_user_id=99,
                reimbursement_user_id=99,
                planned_total_price=Decimal("1500.00"),
                total_nmck=Decimal("1500.00"),
                nmck=Decimal("1500.00"),
                contract_price=Decimal("1500.00"),
                acceptance_doc_name="Чек №501",
                acceptance_doc_number="501",
                acceptance_doc_date=date(2026, 12, 10),
                acceptance_doc_amount=Decimal("1500.00"),
                acceptance_docs=[{"type": "Чек", "number": "501", "amount": 1500.0, "receipt_id": 701}],
            )
            db.add(p)
            await db.flush()
            db.add(Wish(id=801, org_id=1, title="Возмещение 4958", status="converted", source="advance_report", purchase_id=4958, created_by=99))
            await db.flush()
            db.add(WishItem(id=811, wish_id=801, item_name="Канцтовары", quantity=Decimal("1"), unit="шт", unit_price=Decimal("1500.00"), total_price=Decimal("1500.00")))
            db.add(WishApproval(id=821, wish_id=801, user_id=5, order_num=0, status="approved"))
            db.add(WishMember(id=831, wish_id=801, user_id=99, role="participant"))
            p.wish_id = 801
            db.add(PurchaseReceipt(id=701, purchase_id=4958, fiscal_document_number=501, total_sum=Decimal("1500.00"), source="qr_scan"))
            await db.flush()
            pi = PurchaseItem(id=601, purchase_id=4958, wish_item_id=811, item_name="Канцтовары", quantity=Decimal("1"), unit="шт", unit_price=Decimal("1500.00"), total_price=Decimal("1500.00"), receipt_id=701)
            db.add(pi)
            await db.flush()
            ci = ContractItem(id=611, purchase_id=4958, source_item_id=601, name="Канцтовары", quantity=Decimal("1"), unit="шт", unit_price=Decimal("1500.00"), total=Decimal("1500.00"))
            db.add(ci)
            await db.flush()
            db.add(DeliveryItem(id=621, purchase_id=4958, contract_item_id=611, purchase_item_id=601, name="Канцтовары", qty=Decimal("1"), unit_price=Decimal("1500.00"), total=Decimal("1500.00")))
            db.add(BankStatementImport(id=301, file_name="stmt.txt", org_id=1))
            await db.flush()
            db.add(BankPayment(id=311, import_id=301, amount=Decimal("1500.00"), matched_purchase_id=4958, matched_confirmed=True))
            db.add(Payment(id=321, purchase_id=4958, bank_payment_id=311, amount=Decimal("1500.00"), matched_confirmed=True, confirmed_by_statement=True))
            await db.commit()

    asyncio.run(_seed())


def test_account_owner_can_rollback_delivered_advance_purchase(monkeypatch):
    """account_owner откатывает статус delivered -> wishes и contracted; Wish(801) остаётся."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)
        owner = _make_user(5, "account_owner", org_id=1)

        from app.auth import object_visibility
        monkeypatch.setattr(object_visibility, "ensure_purchase_visible", AsyncMock(return_value=MagicMock()))
        from app.services import purchase_amounts
        monkeypatch.setattr(
            purchase_amounts,
            "load_purchase_amounts",
            AsyncMock(return_value={4958: purchase_amounts.PurchaseAmounts(plan=Decimal("1500"), contract=Decimal("1500"), fact=Decimal("1500"), paid=None, effective=Decimal("1500"), effective_source="fact")}),
        )

        client = _make_client(Session, owner, purchase_transitions_router.router)
        resp = client.post("/api/purchases/4958/transition?status=wishes")
        assert resp.status_code == 200, resp.text
        assert resp.json()["id"] == 4958
        assert resp.json()["status"] == "wishes"

        async def _check_wish():
            async with Session() as s:
                assert await s.get(Wish, 801) is not None

        asyncio.run(_check_wish())

        resp2 = client.post("/api/purchases/4958/transition?status=contracted")
        assert resp2.status_code == 200, resp2.text
        assert resp2.json()["status"] == "contracted"
    finally:
        asyncio.run(engine.dispose())


def test_employee_cannot_rollback_delivered_purchase(monkeypatch):
    """Обычный employee не может откатить статус закупки из delivered."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)
        emp = _make_user(99, "employee", org_id=1)

        from app.auth import object_visibility
        monkeypatch.setattr(object_visibility, "ensure_purchase_visible", AsyncMock(return_value=MagicMock()))

        client = _make_client(Session, emp, purchase_transitions_router.router)
        resp = client.post("/api/purchases/4958/transition?status=wishes")
        assert resp.status_code in (403, 422), resp.text
    finally:
        asyncio.run(engine.dispose())


def test_account_owner_can_delete_delivered_advance_with_fks(monkeypatch):
    """account_owner удаляет закупку 4958 (delivered): Wish(801) 1-к-1 удаляется вместе с ней."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)
        owner = _make_user(5, "account_owner", org_id=1)

        from app.auth import object_visibility
        async def _vis(user, pid, db):
            return await db.get(Purchase, pid)
        monkeypatch.setattr(object_visibility, "ensure_purchase_visible", _vis)

        client = _make_client(Session, owner, purchases_router.router)
        resp = client.delete("/api/purchases/4958")
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"ok": True}

        async def _verify():
            async with Session() as s:
                assert await s.get(Purchase, 4958) is None
                assert await s.get(Wish, 801) is None
                assert await s.get(WishItem, 811) is None
                assert await s.get(WishApproval, 821) is None
                assert await s.get(WishMember, 831) is None
                bp = await s.get(BankPayment, 311)
                assert bp is not None and bp.matched_purchase_id is None and bp.matched_confirmed is False
                assert await s.get(Payment, 321) is None
                assert await s.get(DeliveryItem, 621) is None

        asyncio.run(_verify())
    finally:
        asyncio.run(engine.dispose())


def test_employee_cannot_delete_foreign_delivered_purchase(monkeypatch):
    """Посторонний employee не может удалить чужую delivered-закупку (403)."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)
        stranger = _make_user(777, "employee", org_id=1)

        from app.auth import object_visibility
        async def _vis(user, pid, db):
            return await db.get(Purchase, pid)
        monkeypatch.setattr(object_visibility, "ensure_purchase_visible", _vis)

        client = _make_client(Session, stranger, purchases_router.router)
        resp = client.delete("/api/purchases/4958")
        assert resp.status_code == 403, resp.text
    finally:
        asyncio.run(engine.dispose())


def test_account_owner_can_delete_receipt_in_delivered_advance(monkeypatch):
    """account_owner может удалить чек в авансовом отчёте даже в статусе delivered."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)
        owner = _make_user(5, "account_owner", org_id=1)

        client = _make_client(Session, owner, purchase_receipts_router.router)
        resp = client.delete("/api/purchases/4958/receipts/701")
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"status": "ok"}

        async def _verify():
            async with Session() as s:
                assert await s.get(PurchaseReceipt, 701) is None
                assert await s.get(PurchaseItem, 601) is None

        asyncio.run(_verify())
    finally:
        asyncio.run(engine.dispose())


def test_delete_purchase_core_false_keeps_wish():
    """delete_purchase_core(..., delete_linked_wishes=False) отвязывает Wish, не удаляя её."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)

        async def _run():
            async with Session() as s:
                p = await s.get(Purchase, 4958)
                await purchases_router.delete_purchase_core(p, s, delete_linked_wishes=False)
                await s.commit()
            async with Session() as s:
                assert await s.get(Purchase, 4958) is None
                w = await s.get(Wish, 801)
                assert w is not None and w.purchase_id is None

        asyncio.run(_run())
    finally:
        asyncio.run(engine.dispose())


def test_delete_multi_split_keeps_wish_until_last_purchase_deleted(monkeypatch):
    """Для multi-split заявки Wish сохраняется, пока жива вторая закупка; bulk удаляет последнюю -> Wish удаляется."""
    import asyncio
    engine, Session = asyncio.run(_make_async_sqlite_session())
    try:
        _seed_4958_sync(Session)

        async def _add_second():
            async with Session() as s:
                s.add(Purchase(id=4959, subsidy_id=10, status="planned", wish_id=801, subject="Часть 2"))
                await s.commit()

        asyncio.run(_add_second())
        owner = _make_user(5, "account_owner", org_id=1)

        from app.auth import object_visibility, permissions
        async def _vis(user, pid, db):
            return await db.get(Purchase, pid)
        monkeypatch.setattr(object_visibility, "ensure_purchase_visible", _vis)
        monkeypatch.setattr(permissions, "_has_key_in_any_org", AsyncMock(return_value=True))

        client = _make_client(Session, owner, purchase_ops_router.router, purchases_router.router)

        resp = client.delete("/api/purchases/4958")
        assert resp.status_code == 200, resp.text

        async def _check_kept():
            async with Session() as s:
                assert await s.get(Purchase, 4958) is None
                w = await s.get(Wish, 801)
                assert w is not None and w.purchase_id is None

        asyncio.run(_check_kept())

        resp_bulk = client.request("DELETE", "/api/purchases/bulk", json=[4959])
        assert resp_bulk.status_code == 200, resp_bulk.text
        assert resp_bulk.json() == {"deleted": [4959], "failed": []}

        async def _check_deleted():
            async with Session() as s:
                assert await s.get(Purchase, 4959) is None
                assert await s.get(Wish, 801) is None

        asyncio.run(_check_deleted())
    finally:
        asyncio.run(engine.dispose())
