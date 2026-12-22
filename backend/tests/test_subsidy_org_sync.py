"""Целевые тесты синхронизации Subsidy.org_id и Subsidy.contractor_id
при редактировании субсидии (apply_subsidy_update / PUT /api/subsidies/{id}).

Покрывает:
  1) Редактирование субсидии с новым contractor_id обновляет db_subsidy.org_id
     на организацию нового контрагента (через _materialize_org_from_contractor).
  2) Повторное сохранение субсидии с тем же contractor_id, когда
     db_subsidy.org_id был рассинхронизирован (кейс ФАДМ_2026), выравнивает
     db_subsidy.org_id.
  3) При contractor_id=None прежний db_subsidy.org_id сохраняется.
  4) Роутер update_subsidy прокидывает синхронизированный org_id в ответ.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.contractor import Contractor
from app.models.subsidy import Subsidy
from app.schemas.subsidies import SubsidyCreate
from app.services.subsidy_write import apply_subsidy_update


def _make_empty_result():
    res = MagicMock()
    res.first.return_value = None
    res.scalar_one_or_none.return_value = None
    scalars = MagicMock()
    scalars.first.return_value = None
    scalars.all.return_value = []
    res.scalars.return_value = scalars
    return res


def _make_result_with_scalars(items):
    res = MagicMock()
    res.first.return_value = items[0] if items else None
    res.scalar_one_or_none.return_value = items[0] if items else None
    scalars = MagicMock()
    scalars.first.return_value = items[0] if items else None
    scalars.all.return_value = list(items)
    res.scalars.return_value = scalars
    return res


@pytest.mark.asyncio
async def test_update_new_contractor_syncs_org_id():
    """Смена contractor_id обновляет db_subsidy.org_id на организацию нового контрагента."""
    sub = SimpleNamespace(
        id=1, name="Субсидия Тест", year=2026, budget=1000.0,
        contractor_id=10, org_id=100, status="draft",
        ceiling_block_mode="culprits_only",
    )
    user = SimpleNamespace(id=1, username="owner", role="account_owner", org_id=100, full_name="Владелец")
    new_contractor = SimpleNamespace(id=20, name="ВСКС", inn="7700000020")
    new_org = SimpleNamespace(id=200, contractor_id=20, root_org_id=100)

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_make_empty_result())
    db.get = AsyncMock(side_effect=lambda model, ident: new_contractor if model is Contractor and ident == 20 else None)
    db.commit = AsyncMock()
    db.flush = AsyncMock()

    with patch(
        "app.services.subsidy_write._materialize_org_from_contractor",
        new_callable=AsyncMock,
        return_value=new_org,
    ) as mock_mat:
        await apply_subsidy_update(
            db, user, sub,
            {"name": "Субсидия Тест", "contractor_id": 20},
        )

    assert sub.contractor_id == 20
    assert sub.org_id == 200
    mock_mat.assert_awaited_once_with(db, new_contractor, 100, commit=False)
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_resave_same_contractor_fixes_desynced_org_id():
    """Кейс ФАДМ_2026: повторное сохранение с тем же contractor_id чинит разъехавшийся org_id."""
    sub = SimpleNamespace(
        id=42, name="ФАДМ_2026", year=2026, budget=5000000.0,
        contractor_id=20, org_id=999, status="approved",
        ceiling_block_mode="culprits_only",
    )
    user = SimpleNamespace(id=2, username="admin", role="account_owner", org_id=200, full_name="Админ")
    vsks_contractor = SimpleNamespace(id=20, name="ВСКС", inn="7704229050")
    vsks_org = SimpleNamespace(id=200, contractor_id=20, root_org_id=200)

    db = AsyncMock()
    # 1-й execute: дубль-проверка имени (пусто), 2-й execute (внутри _materialize_org_from_contractor): поиск Organization по contractor_id -> vsks_org
    db.execute = AsyncMock(
        side_effect=[
            _make_empty_result(),
            _make_result_with_scalars([vsks_org]),
        ]
    )
    db.get = AsyncMock(side_effect=lambda model, ident: vsks_contractor if model is Contractor and ident == 20 else None)
    db.commit = AsyncMock()
    db.flush = AsyncMock()

    with patch("app.services.signatory_staff.ensure_signatory_staff_for_org", new_callable=AsyncMock):
        await apply_subsidy_update(
            db, user, sub,
            {"name": "ФАДМ_2026", "contractor_id": 20},
        )

    assert sub.contractor_id == 20
    assert sub.org_id == 200
    # _materialize_org_from_contractor вызван с commit=False — транзакция не коммитится внутри сервиса
    db.commit.assert_not_awaited()
    db.flush.assert_awaited_once()


@pytest.mark.asyncio
async def test_update_with_none_contractor_preserves_org_id():
    """При contractor_id=None прежний db_subsidy.org_id не затирается."""
    sub = SimpleNamespace(
        id=3, name="Без контрагента", year=2026, budget=1000.0,
        contractor_id=10, org_id=100, status="draft",
        ceiling_block_mode="culprits_only",
    )
    user = SimpleNamespace(id=1, username="owner", role="account_owner", org_id=100, full_name="Владелец")

    db = AsyncMock()
    db.execute = AsyncMock(return_value=_make_empty_result())
    db.get = AsyncMock()

    with patch(
        "app.services.subsidy_write._materialize_org_from_contractor",
        new_callable=AsyncMock,
    ) as mock_mat:
        await apply_subsidy_update(
            db, user, sub,
            {"name": "Без контрагента", "contractor_id": None},
        )

    assert sub.contractor_id is None
    assert sub.org_id == 100
    db.get.assert_not_awaited()
    mock_mat.assert_not_awaited()


@pytest.mark.asyncio
async def test_router_update_subsidy_returns_synced_org_id():
    """PUT /api/subsidies/{id} (update_subsidy) коммитит и возвращает синхронизированный org_id."""
    from app.routers.subsidies import update_subsidy

    sub = Subsidy(
        id=42, name="ФАДМ_2026", year=2026, budget=5000000.0,
        contractor_id=20, org_id=999, status="draft", created_by=1,
        ceiling_block_mode="culprits_only",
    )
    user = SimpleNamespace(id=1, username="owner", role="account_owner", org_id=200, full_name="Владелец")
    vsks_contractor = SimpleNamespace(id=20, name="ВСКС", inn="7704229050")
    vsks_org = SimpleNamespace(id=200, contractor_id=20, root_org_id=200)

    raw_row = MagicMock()
    raw_row.fetchone.return_value = (42, "ФАДМ_2026", 2026, 5000000.0, None, None)

    db = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            _make_result_with_scalars([sub]),  # select(Subsidy)
            _make_empty_result(),              # dup name check inside apply_subsidy_update
            _make_result_with_scalars([vsks_org]),  # select(Organization) inside _materialize_org_from_contractor
            raw_row,                           # post-commit raw SELECT
        ]
    )
    db.get = AsyncMock(side_effect=lambda model, ident: vsks_contractor if model is Contractor and ident == 20 else None)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.flush = AsyncMock()

    with (
        patch("app.routers.subsidies.calculate_budget_from_categories", new_callable=AsyncMock, return_value=0.0),
        patch("app.routers.subsidies.calculate_ceiling_forecast", new_callable=AsyncMock, return_value={}),
        patch("app.services.signatory_staff.ensure_signatory_staff_for_org", new_callable=AsyncMock),
    ):
        resp = await update_subsidy(
            42,
            SubsidyCreate(name="ФАДМ_2026", year=2026, budget=5000000.0, contractor_id=20),
            db=db,
            current_user=user,
        )

    assert sub.org_id == 200
    assert resp["org_id"] == 200
    assert resp["contractor_id"] == 20
    assert resp["contractor_name"] == "ВСКС"
    assert db.commit.await_count == 1


@pytest.mark.asyncio
async def test_materialize_org_from_contractor_orders_by_id_asc_and_filters_active():
    """При дублях организаций выбирается самая ранняя активная запись (is_active=True, ORDER BY id ASC)."""
    from sqlalchemy.dialects import postgresql

    from app.services.org_dedup import _materialize_org_from_contractor

    contractor = SimpleNamespace(id=20, name="ВСКС", inn="7704229050")
    org_min = SimpleNamespace(id=1, contractor_id=20, root_org_id=1, is_active=True)
    org_dup = SimpleNamespace(id=116, contractor_id=20, root_org_id=1, is_active=True)

    executed_stmts = []

    async def fake_execute(stmt, *args, **kwargs):
        executed_stmts.append(stmt)
        if len(executed_stmts) == 1:
            # Имитируем fallback по ИНН: первый запрос (по contractor_id) пуст
            return _make_empty_result()
        # Второй запрос (по inn) возвращает записи в порядке ORDER BY id ASC
        return _make_result_with_scalars([org_min, org_dup])

    db = AsyncMock()
    db.execute = AsyncMock(side_effect=fake_execute)
    db.flush = AsyncMock()

    with patch("app.services.signatory_staff.ensure_signatory_staff_for_org", new_callable=AsyncMock):
        chosen = await _materialize_org_from_contractor(db, contractor, account_org_id=1, commit=False)

    assert chosen is org_min
    assert chosen.id == 1
    assert len(executed_stmts) == 2

    for stmt in executed_stmts:
        sql = str(stmt.compile(dialect=postgresql.dialect()))
        assert "organizations.is_active IS true" in sql
        assert "ORDER BY organizations.id ASC" in sql
