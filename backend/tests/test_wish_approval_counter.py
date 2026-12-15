"""Unit-тесты для SSOT счётчика согласований заявок и WS-push (без Docker/Postgres).

Проверяют:
1. Заявка из другой org_id / субсидии попадает в `wishes_approval` (/api/tasks/badges),
   `my-pending/count` (/api/approvals/my-pending/count) и список `assigned_to_me=True`
   (/api/wishes/?assigned_to_me=true) для назначенного согласующего.
2. Последовательное согласование (`approval_mode="sequential"`): шаг 1 виден сразу,
   шаг 2 (даже если он также `Wish.assigned_to`) появляется только после одобрения шага 1
   и исчезает после своего согласования.
3. `Wish.assigned_to` работает при отсутствии активных шагов `WishApproval`, но не
   появляется раньше очереди, пока висят pending-шаги других согласующих.
4. `_notify_pending_approvers` и `decide_wish_approval` отправляют WS-событие
   `{"type": "badges_updated"}` в `try/except`, не роняя основной запрос.
"""
from datetime import datetime, timezone
from decimal import Decimal
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateColumn
import pytest

from app.models.organization import Organization
from app.models.plan_excess_approval import PlanExcessApproval, PlanExcessApprovalStep
from app.models.purchase import Purchase
from app.models.purchase_approval import PurchaseApproval
from app.models.purchase_event import PurchaseEvent, PurchaseMember
from app.models.subsidy import Subsidy
from app.models.task import Task, TaskAssignee
from app.models.user import User
from app.models.wish import Wish
from app.models.wish_item import WishItem
from app.models.wish_approval import WishApproval
from app.models.wish_member import WishMember
from app.models.feo_category import FeoCategory
from app.models.chat_room import ChatRoom, ChatParticipant
from app.models.chat_message import ChatMessage, MessageRead

from app.services.pending_wish_approvals import (
    collect_pending_wish_ids_for_user,
    count_pending_wishes_for_user,
)
from app.routers import purchase_approvals as pa_router
from app.routers import task_badges as tb_router
from app.routers import wish_lists as wl_router
from app.routers import wish_approvals as wa_router
from app.services import wish_access


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(CreateColumn, "sqlite")
def _compile_create_column_sqlite(element, compiler, **kw):
    return compiler.visit_create_column(element, **kw).replace("::jsonb", "")


class _AsyncSessionAdapter:
    """Минимальный async-адаптер поверх sync SQLAlchemy Session (SQLite :memory:)."""

    def __init__(self, sync_session):
        self._s = sync_session

    async def execute(self, stmt, *args, **kwargs):
        return self._s.execute(stmt, *args, **kwargs)

    async def get(self, entity, ident, *args, **kwargs):
        return self._s.get(entity, ident, *args, **kwargs)

    def add(self, instance):
        self._s.add(instance)

    async def flush(self):
        self._s.flush()

    async def commit(self):
        self._s.commit()

    async def rollback(self):
        self._s.rollback()


def _make_memory_db():
    engine = sa.create_engine("sqlite:///:memory:")
    tables = [
        Organization.__table__,
        User.__table__,
        Subsidy.__table__,
        Purchase.__table__,
        PurchaseApproval.__table__,
        PurchaseMember.__table__,
        PurchaseEvent.__table__,
        PlanExcessApproval.__table__,
        PlanExcessApprovalStep.__table__,
        Task.__table__,
        TaskAssignee.__table__,
        ChatRoom.__table__,
        ChatParticipant.__table__,
        ChatMessage.__table__,
        MessageRead.__table__,
        FeoCategory.__table__,
        Wish.__table__,
        WishItem.__table__,
        WishApproval.__table__,
        WishMember.__table__,
    ]
    for tbl in tables:
        tbl.create(engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    sync_s = Session()
    return _AsyncSessionAdapter(sync_s), sync_s


def _seed_users_and_orgs(sync_s):
    org1 = Organization(id=1, name="Орг 1", is_active=True)
    org2 = Organization(id=2, name="Орг 2", is_active=True)
    lyubarets = User(
        id=10, username="lyubarets", password_hash="x", role="manager",
        full_name="Любарец А.", org_id=1,
    )
    tsyganov = User(
        id=20, username="tsyganov", password_hash="x", role="employee",
        full_name="Цыганов Б.", org_id=1,
    )
    tsyganov._active_org_ids = [1]
    step1_user = User(
        id=30, username="step1", password_hash="x", role="employee",
        full_name="Первый Согласующий", org_id=1,
    )
    step1_user._active_org_ids = [1]
    sync_s.add_all([org1, org2, lyubarets, tsyganov, step1_user])
    sync_s.commit()
    return lyubarets, tsyganov, step1_user


@pytest.mark.asyncio
async def test_cross_org_wish_counted_in_badges_and_my_pending(monkeypatch):
    db, sync_s = _make_memory_db()
    lyubarets, tsyganov, _ = _seed_users_and_orgs(sync_s)

    # Заявка создана в org_id=2, тогда как у Цыганова active_org_id = [1]
    wish = Wish(
        id=101, org_id=2, subsidy_id=55, title="Кросс-орг заявка",
        status="submitted", created_by=lyubarets.id, approval_mode="sequential",
        estimated_price=Decimal("1000.00"), quantity=Decimal("2"),
    )
    wa = WishApproval(
        id=201, wish_id=wish.id, user_id=tsyganov.id, order_num=0,
        role_name="Руководитель", approver_full_name=tsyganov.full_name,
        status="pending",
    )
    sync_s.add_all([wish, wa])
    sync_s.commit()

    import app.services.subsidy_revision_pending as srp

    async def _no_revisions(session, user):
        return []

    monkeypatch.setattr(srp, "collect_my_pending_subsidy_revisions", _no_revisions)

    # 1. SSOT
    assert await collect_pending_wish_ids_for_user(db, tsyganov.id) == [101]
    assert await count_pending_wishes_for_user(db, tsyganov.id) == 1

    # 2. /api/tasks/badges (wishes_approval) даже при переданном org_id=1
    badges = await tb_router.get_badges(org_id=1, db=db, current_user=tsyganov)
    assert badges["wishes_approval"] == 1

    # 3. /api/approvals/my-pending/count
    pending_count = await pa_router.my_pending_approvals_count(db=db, current_user=tsyganov)
    assert pending_count["wish"] == 1
    assert pending_count["total"] == 1


@pytest.mark.asyncio
async def test_sequential_step1_vs_step2_and_disappears_after_approval(monkeypatch):
    db, sync_s = _make_memory_db()
    lyubarets, tsyganov, step1_user = _seed_users_and_orgs(sync_s)

    wish = Wish(
        id=102, org_id=2, title="Последовательная заявка",
        status="submitted", created_by=lyubarets.id,
        assigned_to=tsyganov.id, approval_mode="sequential",
    )
    wa1 = WishApproval(
        id=202, wish_id=wish.id, user_id=step1_user.id, order_num=0,
        role_name="Нач. отдела", approver_full_name=step1_user.full_name, status="pending",
    )
    wa2 = WishApproval(
        id=203, wish_id=wish.id, user_id=tsyganov.id, order_num=1,
        role_name="Директор", approver_full_name=tsyganov.full_name, status="pending",
    )
    sync_s.add_all([wish, wa1, wa2])
    sync_s.commit()

    import app.services.subsidy_revision_pending as srp

    async def _no_revisions(session, user):
        return []

    monkeypatch.setattr(srp, "collect_my_pending_subsidy_revisions", _no_revisions)

    # Пока шаг 1 pending — видит только step1_user, а Цыганов (шаг 2 + assigned_to) видит 0
    assert (await tb_router.get_badges(org_id=1, db=db, current_user=step1_user))["wishes_approval"] == 1
    assert (await pa_router.my_pending_approvals_count(db=db, current_user=step1_user))["wish"] == 1
    assert (await tb_router.get_badges(org_id=1, db=db, current_user=tsyganov))["wishes_approval"] == 0
    assert (await pa_router.my_pending_approvals_count(db=db, current_user=tsyganov))["wish"] == 0

    # Шаг 1 согласован -> теперь видит Цыганов (шаг 2), у step1_user становится 0
    wa1.status = "approved"
    wa1.decided_at = datetime.now(timezone.utc)
    sync_s.commit()

    assert (await tb_router.get_badges(org_id=1, db=db, current_user=step1_user))["wishes_approval"] == 0
    assert (await tb_router.get_badges(org_id=1, db=db, current_user=tsyganov))["wishes_approval"] == 1
    assert (await pa_router.my_pending_approvals_count(db=db, current_user=tsyganov))["wish"] == 1

    # Шаг 2 согласован -> у Цыганова счётчик исчезает
    wa2.status = "approved"
    wish.status = "approved"
    sync_s.commit()

    assert (await tb_router.get_badges(org_id=1, db=db, current_user=tsyganov))["wishes_approval"] == 0
    assert (await pa_router.my_pending_approvals_count(db=db, current_user=tsyganov))["wish"] == 0


@pytest.mark.asyncio
async def test_assigned_to_fallback_only_without_active_approval_steps():
    db, sync_s = _make_memory_db()
    lyubarets, tsyganov, step1_user = _seed_users_and_orgs(sync_s)

    # Без цепочки WishApproval — assigned_to считается
    w_direct = Wish(
        id=103, org_id=2, title="Прямая заявка",
        status="submitted", created_by=lyubarets.id, assigned_to=tsyganov.id,
    )
    # С активным шагом WishApproval на другого человека — assigned_to НЕ считается
    w_chained = Wish(
        id=104, org_id=2, title="С чужим шагом",
        status="submitted", created_by=lyubarets.id, assigned_to=tsyganov.id,
    )
    wa_other = WishApproval(
        id=204, wish_id=w_chained.id, user_id=step1_user.id, order_num=0,
        role_name="Нач. отдела", approver_full_name=step1_user.full_name, status="pending",
    )
    sync_s.add_all([w_direct, w_chained, wa_other])
    sync_s.commit()

    assert await collect_pending_wish_ids_for_user(db, tsyganov.id) == [103]


@pytest.mark.asyncio
async def test_build_wishes_query_assigned_to_me_ignores_subsidy_and_org_filter(monkeypatch):
    db, sync_s = _make_memory_db()
    lyubarets, tsyganov, _ = _seed_users_and_orgs(sync_s)

    wish = Wish(
        id=105, org_id=2, subsidy_id=888, title="Невидимая субсидия",
        status="submitted", created_by=lyubarets.id,
    )
    wa = WishApproval(
        id=205, wish_id=wish.id, user_id=tsyganov.id, order_num=0,
        role_name="Согласующий", approver_full_name=tsyganov.full_name, status="pending",
    )
    sync_s.add_all([wish, wa])
    sync_s.commit()

    async def _only_subsidy_999(user, session, scope):
        return [999]

    monkeypatch.setattr(wl_router, "get_visible_subsidy_ids", _only_subsidy_999)
    monkeypatch.setattr(wl_router, "get_org_filter", lambda u: [1])

    q = await wl_router._build_wishes_query(
        sa.select(Wish.id), tsyganov, db, assigned_to_me=True,
    )
    ids = (await db.execute(q)).scalars().all()
    assert ids == [105]


@pytest.mark.asyncio
async def test_ws_badges_updated_sent_and_resilient(monkeypatch):
    db, sync_s = _make_memory_db()
    lyubarets, tsyganov, step1_user = _seed_users_and_orgs(sync_s)

    wish = Wish(
        id=106, org_id=1, title="WS push test",
        status="submitted", created_by=lyubarets.id, approval_mode="sequential",
    )
    wa1 = WishApproval(
        id=206, wish_id=wish.id, user_id=step1_user.id, order_num=0,
        role_name="Шаг 1", approver_full_name=step1_user.full_name, status="pending",
    )
    wa2 = WishApproval(
        id=207, wish_id=wish.id, user_id=tsyganov.id, order_num=1,
        role_name="Шаг 2", approver_full_name=tsyganov.full_name, status="pending",
    )
    sync_s.add_all([wish, wa1, wa2])
    sync_s.commit()

    sent_events: list[tuple[int, dict]] = []

    async def _fake_send_to_user(uid: int, data: dict):
        sent_events.append((uid, data))
        if uid == step1_user.id:
            raise RuntimeError("ws broken")

    import app.chat_manager as cm
    monkeypatch.setattr(cm.manager, "send_to_user", _fake_send_to_user)

    import app.notifications as notif

    async def _noop_notify(*args, **kwargs):
        return None

    monkeypatch.setattr(notif, "notify_wish_approval_step", _noop_notify)

    # 1. _notify_pending_approvers шлёт badges_updated первому шагу и не падает при ошибке WS
    await wish_access._notify_pending_approvers(wish, db, lyubarets.full_name)
    assert (step1_user.id, {"type": "badges_updated"}) in sent_events

    # 2. decide_wish_approval шлёт badges_updated следующему шагу (Цыганову) и не падает
    sent_events.clear()
    res = await wa_router.decide_wish_approval(
        wid=wish.id,
        approval_id=wa1.id,
        body={"decision": "approved"},
        db=db,
        current_user=step1_user,
    )
    assert res["status"] == "submitted"
    assert (tsyganov.id, {"type": "badges_updated"}) in sent_events
    assert (step1_user.id, {"type": "badges_updated"}) in sent_events
