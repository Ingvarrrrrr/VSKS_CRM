"""Unit-тесты поиска и обогащения контрагентов по ИНН (без живой PostgreSQL)."""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import UploadFile
from sqlalchemy.dialects import postgresql

from app.models.contractor import Contractor
from app.routers import contractors as contractors_router
from app.routers import contractors_directory as directory_router
from app.routers import contractors_enrich as enrich_router
from app.routers import contractors_import as import_router
from app.routers import contractors_lookup as lookup_router
from app.services import contractor_lookup as lookup_service


def _mock_httpx_client(monkeypatch, rows_payload: list[dict]):
    """Подменяет httpx.AsyncClient на мок ответа egrul.nalog.ru."""
    import httpx

    post_resp = MagicMock()
    post_resp.json.return_value = {"t": "fake-token"}
    get_resp = MagicMock()
    get_resp.json.return_value = {"rows": rows_payload}

    client_inst = AsyncMock()
    client_inst.post = AsyncMock(return_value=post_resp)
    client_inst.get = AsyncMock(return_value=get_resp)
    client_inst.__aenter__ = AsyncMock(return_value=client_inst)
    client_inst.__aexit__ = AsyncMock(return_value=False)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_inst)
    return client_inst


class _FakeScalarResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return self

    def all(self):
        return list(self._items)

    def first(self):
        return self._items[0] if self._items else None

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar(self):
        return self._items[0] if self._items else None


class _FakeRowsResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


# ---------------------------------------------------------------------------
# 1. fetch_egrul_row — строгая фильтрация по ИНН и выбор действующей записи
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_egrul_row_picks_exact_inn_not_blindly_first(monkeypatch):
    import asyncio

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    target_inn = "7707083893"
    rows = [
        {"i": "9999999999", "c": "ЧУЖАЯ ОРГАНИЗАЦИЯ"},
        {"i": target_inn, "c": "ПАО СБЕРБАНК", "o": "1027700132195"},
    ]
    _mock_httpx_client(monkeypatch, rows)

    result = await lookup_service.fetch_egrul_row(target_inn, poll_delay=0)

    assert result is not None
    assert result["i"] == target_inn
    assert result["c"] == "ПАО СБЕРБАНК"


@pytest.mark.asyncio
async def test_fetch_egrul_row_returns_none_when_only_foreign_inn(monkeypatch):
    import asyncio

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    rows = [
        {"i": "1111111111", "c": "ЧУЖАЯ 1"},
        {"i": "2222222222", "c": "ЧУЖАЯ 2"},
    ]
    _mock_httpx_client(monkeypatch, rows)

    result = await lookup_service.fetch_egrul_row("7707083893", poll_delay=0)

    assert result is None


@pytest.mark.asyncio
async def test_fetch_egrul_row_prefers_active_row_without_termination_date(monkeypatch):
    import asyncio

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    target_inn = "7707083893"
    rows = [
        {"i": target_inn, "c": "ЛИКВИДИРОВАННАЯ", "e": "15.05.2019", "s": "Прекратило деятельность"},
        {"i": target_inn, "c": "ДЕЙСТВУЮЩАЯ", "o": "1027700132195"},
    ]
    _mock_httpx_client(monkeypatch, rows)

    result = await lookup_service.fetch_egrul_row(target_inn, poll_delay=0)

    assert result is not None
    assert result["c"] == "ДЕЙСТВУЮЩАЯ"


@pytest.mark.asyncio
async def test_fetch_egrul_row_falls_back_to_first_exact_if_all_terminated(monkeypatch):
    import asyncio

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    target_inn = "7707083893"
    rows = [
        {"i": target_inn, "c": "ПЕРВАЯ ЗАКРЫТАЯ", "e": "01.01.2018"},
        {"i": target_inn, "c": "ВТОРАЯ ЗАКРЫТАЯ", "e": "01.01.2020"},
    ]
    _mock_httpx_client(monkeypatch, rows)

    result = await lookup_service.fetch_egrul_row(target_inn, poll_delay=0)

    assert result is not None
    assert result["c"] == "ПЕРВАЯ ЗАКРЫТАЯ"


# ---------------------------------------------------------------------------
# 2. lookup_inn Step 0 uses func.trim(Contractor.inn)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_lookup_inn_local_step_uses_trim_inn():
    executed_sql = []
    contractor = Contractor(id=10, name="ООО Тест", inn="7707083893")

    async def fake_execute(stmt):
        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        executed_sql.append(compiled)
        return _FakeScalarResult([contractor])

    db = AsyncMock()
    db.execute = fake_execute

    res = await lookup_router.lookup_inn(
        inn=" 7707083893 ",
        force_egrul=False,
        current_user=SimpleNamespace(id=1),
        db=db,
    )

    assert res["id"] == 10
    assert res["_source"] == "local"
    assert executed_sql
    assert "trim(contractors.inn)" in executed_sql[0].lower()


# ---------------------------------------------------------------------------
# 3. Search by full_name & trim(inn) in contractors and contractors_directory
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_list_contractors_search_includes_full_name_and_trim_inn(monkeypatch):
    executed_sql = []

    async def fake_execute(stmt):
        compiled = stmt.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
        executed_sql.append(str(compiled))
        return _FakeScalarResult([])

    db = AsyncMock()
    db.execute = fake_execute
    monkeypatch.setattr(contractors_router, "filter_contractor_payload", AsyncMock(return_value=[]))

    await contractors_router.list_contractors(
        db=db,
        current_user=SimpleNamespace(id=1),
        search="Сбербанк",
        limit=50,
    )

    sql = executed_sql[0].lower()
    assert "contractors.full_name" in sql
    assert "trim(contractors.inn)" in sql
    assert "then 3" in sql
    assert "else 4" in sql


@pytest.mark.asyncio
async def test_list_contractors_with_stats_search_includes_full_name_and_trim_inn(monkeypatch):
    executed_sql = []

    async def fake_execute(stmt):
        executed_sql.append(str(stmt.compile(dialect=postgresql.dialect())))
        if len(executed_sql) == 1:
            return _FakeScalarResult([0])
        return _FakeScalarResult([])

    db = AsyncMock()
    db.execute = fake_execute
    monkeypatch.setattr(directory_router, "filter_contractor_payload", AsyncMock(return_value=[]))

    res = await directory_router.list_contractors_with_stats(
        db=db,
        current_user=SimpleNamespace(id=1),
        search=" Сбербанк ",
        offset=0,
        limit=50,
        category=None,
    )

    assert res == {"items": [], "total": 0}
    sql = executed_sql[0].lower()
    assert "contractors.full_name" in sql
    assert "trim(contractors.inn)" in sql


# ---------------------------------------------------------------------------
# 4. Защита Contractor.name собственных организаций (Organization.contractor_id)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_import_mapped_protects_own_organization_name(monkeypatch):
    own_org_c = Contractor(id=1, name="ВСКС", inn="7701000001", ogrn=None, kpp=None, address=None)
    regular_c = Contractor(id=2, name="Ромашка", inn="7702000002", ogrn=None, kpp=None, address=None)

    rows = [
        ["Наименование", "ИНН", "ОГРН", "КПП", "Адрес"],
        ["ВСЕРОССИЙСКИЙ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ", "7701000001", "1027700000001", "770101001", "г. Москва"],
        ["ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ РОМАШКА", "7702000002", "1027700000002", "770201001", "г. Казань"],
    ]
    monkeypatch.setattr(import_router, "_parse_file_to_rows", lambda fname, content: (rows, 0))
    monkeypatch.setattr(import_router, "get_org_contractor_ids", AsyncMock(return_value={1}))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_FakeScalarResult([own_org_c, regular_c]))
    db.commit = AsyncMock()

    upload = UploadFile(filename="test.xlsx", file=BytesIO(b"dummy"))
    user = SimpleNamespace(id=1, org_id=1)

    res = await import_router.contractors_import_mapped(
        file=upload,
        db=db,
        current_user=user,
        col_name=0,
        col_inn=1,
        col_ogrn=2,
        col_kpp=3,
        col_address=4,
        col_postal_address=None,
        col_signatory=None,
        col_signatory_basis=None,
        col_contact_person=None,
        col_phone=None,
        col_email=None,
        col_org_phone=None,
        col_org_email=None,
        col_settlement_account=None,
        col_bank_name=None,
        col_bik=None,
        col_correspondent_account=None,
        col_bank_details=None,
        col_org_type=None,
        col_manual_product_categories=None,
        header_row_offset=0,
    )

    assert res["updated"] == 2
    assert own_org_c.name == "ВСКС"
    assert own_org_c.ogrn == "1027700000001"
    assert own_org_c.kpp == "770101001"
    assert own_org_c.address == "г. Москва"
    assert regular_c.name == "ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ РОМАШКА"


@pytest.mark.asyncio
async def test_enrich_all_from_egrul_protects_own_organization_name(monkeypatch):
    long_own_name = "ВСЕРОССИЙСКАЯ ОБЩЕСТВЕННАЯ МОЛОДЕЖНАЯ ОРГАНИЗАЦИЯ СТУДЕНЧЕСКИЙ КОРПУС СПАСАТЕЛЕЙ"
    own_c = Contractor(id=10, name=long_own_name, inn="7701000001", full_name=None, ogrn=None, kpp=None, address=None)
    other_c = Contractor(id=20, name="О" * 85, inn="7702000002", full_name=None, ogrn=None, kpp=None, address=None)

    async def fake_egrul_contractor(inn, name, db):
        if inn == "7701000001":
            return Contractor(name="ВОМО ВСКС", full_name="ПОЛНОЕ ЕГРЮЛ ВСКС", ogrn="111", kpp="222", address="Москва")
        return Contractor(name="ООО КОРОТКОЕ", full_name="ООО ПОЛНОЕ", ogrn="333", kpp="444", address="Казань")

    import app.routers.purchase_receipts as pr_mod
    monkeypatch.setattr(pr_mod, "_create_or_enrich_contractor_from_receipt", fake_egrul_contractor)
    monkeypatch.setattr(enrich_router, "get_org_contractor_ids", AsyncMock(return_value={10}))

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_FakeScalarResult([own_c, other_c]))
    db.commit = AsyncMock()

    res = await enrich_router.enrich_all_contractors_from_egrul(limit=50, db=db, _user=SimpleNamespace(id=1))

    assert res["enriched"] == 2
    assert own_c.name == long_own_name
    assert own_c.full_name == "ПОЛНОЕ ЕГРЮЛ ВСКС"
    assert own_c.ogrn == "111"
    assert other_c.name == "ООО КОРОТКОЕ"
    assert other_c.full_name == "ООО ПОЛНОЕ"


@pytest.mark.asyncio
async def test_enrich_from_receipts_protects_own_organization_name(monkeypatch):
    own_c = Contractor(id=10, name="Мой Штаб ВСКС", inn="7701000001", full_name=None, ogrn=None, kpp=None, address=None)
    other_c = Contractor(id=20, name="Длинное имя магазина из чека", inn="7702000002", full_name=None, ogrn=None)

    async def fake_egrul_contractor(inn, name, db):
        if inn == "7701000001":
            return Contractor(name="ВОМО ВСКС", full_name="ПОЛНОЕ НАЗВАНИЕ ВСКС", ogrn="111", kpp="222", address="Москва")
        return Contractor(name="ООО МАГАЗИН", full_name="ООО МАГАЗИН ПОЛНОЕ", ogrn="333")

    import app.routers.purchase_receipts as pr_mod
    monkeypatch.setattr(pr_mod, "_create_or_enrich_contractor_from_receipt", fake_egrul_contractor)
    monkeypatch.setattr(enrich_router, "get_org_contractor_ids", AsyncMock(return_value={10}))

    call_idx = 0

    async def fake_execute(stmt):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return _FakeRowsResult([("7701000001",), ("7702000002",)])
        if call_idx == 2:
            return _FakeScalarResult([own_c])
        return _FakeScalarResult([other_c])

    db = AsyncMock()
    db.execute = fake_execute
    db.commit = AsyncMock()

    res = await enrich_router.enrich_contractors_from_receipts(limit=50, db=db, _user=SimpleNamespace(id=1))

    assert res["enriched"] == 2
    assert res["name_shortened"] == 1
    assert own_c.name == "Мой Штаб ВСКС"
    assert own_c.full_name == "ПОЛНОЕ НАЗВАНИЕ ВСКС"
    assert own_c.ogrn == "111"
    assert other_c.name == "ООО МАГАЗИН"
    assert other_c.full_name == "Длинное имя магазина из чека" or other_c.full_name == "ООО МАГАЗИН ПОЛНОЕ"
