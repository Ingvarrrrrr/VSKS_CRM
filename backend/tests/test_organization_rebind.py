"""Целевые тесты отвязки (contractor_id=None) и перепривязки контрагента в PUT /api/organizations/{org_id}."""
import os
import re

os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-for-production")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import ARRAY as PG_ARRAY, JSONB as PG_JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.contractor import Contractor
from app.models.organization import Organization
from app.models.user import User
from app.routers import organizations as organizations_router


@compiles(PG_JSONB, "sqlite")
def _compile_jsonb_sqlite(element, compiler, **kw):
    return "JSON"


@compiles(PG_ARRAY, "sqlite")
def _compile_array_sqlite(element, compiler, **kw):
    return "JSON"


class _SyncAsyncSession:
    """Адаптер синхронной SQLite-сессии под async-интерфейс (fallback без aiosqlite)."""

    def __init__(self, sync_session):
        self._s = sync_session

    def add(self, obj):
        return self._s.add(obj)

    async def execute(self, stmt, *args, **kwargs):
        return self._s.execute(stmt, *args, **kwargs)

    async def get(self, model, ident, **kwargs):
        return self._s.get(model, ident, **kwargs)

    async def flush(self):
        self._s.flush()

    async def commit(self):
        self._s.commit()

    async def refresh(self, obj, attribute_names=None):
        self._s.refresh(obj, attribute_names=attribute_names)

    async def close(self):
        self._s.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.close_sync()

    def close_sync(self):
        self._s.close()


class _SyncAsyncEngine:
    def __init__(self, sync_engine):
        self._sync_engine = sync_engine

    def dispose_sync(self):
        self._sync_engine.dispose()


def _build_sqlite_tables(conn) -> None:
    import app.models  # noqa: F401
    from app.database import Base

    Base.metadata.create_all(conn)


def _make_sqlite_session_factory():
    try:
        import asyncio
        import aiosqlite  # noqa: F401

        engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

        @event.listens_for(engine.sync_engine, "connect")
        def _set_fk(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        async def _init():
            async with engine.begin() as conn:
                await conn.run_sync(_build_sqlite_tables)

        asyncio.run(_init())
        Session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        return engine, Session, True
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
        return _SyncAsyncEngine(sync_engine), lambda: _SyncAsyncSession(sync_maker()), False


def _dispose_engine(engine, is_async: bool) -> None:
    if is_async:
        import asyncio
        asyncio.run(engine.dispose())
    else:
        engine.dispose_sync()


def _make_client(Session, user: User) -> TestClient:
    async def _override_db():
        async with Session() as s:
            yield s

    app = FastAPI()
    app.include_router(organizations_router.router)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = _override_db
    return TestClient(app)


def _seed_orgs_and_contractors(Session) -> None:
    import asyncio

    async def _seed():
        async with Session() as db:
            db.add(Contractor(
                id=10,
                name='ООО "ДЕЛЬМОНТ"',
                full_name='ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "ДЕЛЬМОНТ"',
                inn="7701000010",
                kpp="770101001",
                ogrn="1027700000010",
                address="г. Москва, ул. Дельмонтовая, д. 1",
                signatory_last_name="Иванов",
                signatory_first_name="Иван",
                signatory_position="Директор",
            ))
            db.add(Contractor(
                id=20,
                name="ВСКС",
                full_name="ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ",
                inn="7702000020",
                kpp="770201001",
                ogrn="1027700000020",
                address="г. Москва, ул. Спасателей, д. 2",
                signatory_last_name="Козлов",
                signatory_first_name="Алексей",
                signatory_position="Руководитель",
            ))
            db.add(Organization(id=1, contractor_id=10, is_active=True))
            await db.commit()

    asyncio.run(_seed())


def _admin_user() -> User:
    return User(id=1, username="admin", full_name="Admin", password_hash="x", role="superadmin", org_id=1)


def _get_org_contractor_id(Session, org_id: int):
    import asyncio

    async def _load():
        async with Session() as db:
            row = (await db.execute(select(Organization.contractor_id).where(Organization.id == org_id))).scalar_one()
            return row

    return asyncio.run(_load())


def test_put_organization_unlink_contractor_id_none():
    """Передача contractor_id=None реально сбрасывает org.contractor_id в None и не автопривязывает старый ИНН."""
    engine, Session, is_async = _make_sqlite_session_factory()
    try:
        _seed_orgs_and_contractors(Session)
        client = _make_client(Session, _admin_user())

        resp = client.put(
            "/api/organizations/1",
            json={
                "name": 'ООО "ДЕЛЬМОНТ"',
                "inn": "7701000010",
                "contractor_id": None,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["contractor_id"] is None
        assert body["name"] is None
        assert body["inn"] is None
        assert _get_org_contractor_id(Session, 1) is None
    finally:
        _dispose_engine(engine, is_async)


def test_put_organization_rebind_to_another_contractor_and_keep_existing_requisites():
    """Перепривязка на нового контрагента обновляет org.contractor_id и не портит существующие поля нового контрагента."""
    engine, Session, is_async = _make_sqlite_session_factory()
    try:
        _seed_orgs_and_contractors(Session)
        client = _make_client(Session, _admin_user())

        resp = client.put(
            "/api/organizations/1",
            json={
                "name": 'ООО "ДЕЛЬМОНТ"',
                "inn": "7701000010",
                "contractor_id": 20,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["contractor_id"] == 20
        assert body["name"] == "ВСКС"
        assert body["inn"] == "7702000020"
        assert body["address"] == "г. Москва, ул. Спасателей, д. 2"
        assert _get_org_contractor_id(Session, 1) == 20
    finally:
        _dispose_engine(engine, is_async)


def test_put_organization_unlink_then_rebind_and_omit_keeps_link():
    """После отвязки можно привязать другого контрагента; запрос без contractor_id сохраняет текущую привязку."""
    engine, Session, is_async = _make_sqlite_session_factory()
    try:
        _seed_orgs_and_contractors(Session)
        client = _make_client(Session, _admin_user())

        r_unlink = client.put("/api/organizations/1", json={"name": "Временно", "contractor_id": None})
        assert r_unlink.status_code == 200, r_unlink.text
        assert r_unlink.json()["contractor_id"] is None

        r_rebind = client.put("/api/organizations/1", json={"name": "ВСКС", "contractor_id": 20})
        assert r_rebind.status_code == 200, r_rebind.text
        assert r_rebind.json()["contractor_id"] == 20
        assert r_rebind.json()["name"] == "ВСКС"

        r_omit = client.put("/api/organizations/1", json={"name": "ВСКС Обновлённая"})
        assert r_omit.status_code == 200, r_omit.text
        assert r_omit.json()["contractor_id"] == 20
        assert r_omit.json()["name"] == "ВСКС Обновлённая"
    finally:
        _dispose_engine(engine, is_async)


def test_put_organization_rebind_unknown_contractor_returns_404():
    """Передача несуществующего contractor_id отдаёт 404, а не 500."""
    engine, Session, is_async = _make_sqlite_session_factory()
    try:
        _seed_orgs_and_contractors(Session)
        client = _make_client(Session, _admin_user())

        resp = client.put(
            "/api/organizations/1",
            json={"name": "Тест", "contractor_id": 999999},
        )
        assert resp.status_code == 404, resp.text
    finally:
        _dispose_engine(engine, is_async)
