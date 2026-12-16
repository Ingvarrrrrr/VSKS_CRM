"""purchase_list_visibility.py — единый фильтр видимости/scope/org для
Purchase-запросов (ПРАВИЛО №6).

Вынесено из app/routers/purchases.py::list_purchases (перф-задача 21.10.2026,
«значок потолка — отдельной лёгкой ручкой»): GET /api/purchases/ceiling-badges
обязан видеть РОВНО ТЕ ЖЕ закупки, что и реестр (GET /api/purchases/), одной
формулой — а не второй копией той же логики (видел бы закупку, которую
реестр скрывает, или наоборот). Обе ручки строят select(Purchase)... и зовут
apply_purchase_visibility(q, ...) ПЕРЕД остальными, контентными фильтрами
(contract_id/status/search и т.д. — те не входят сюда, это не вопрос
видимости, а вопрос содержимого выдачи).

Что входит (дословно перенесённая логика list_purchases):
  1. org_filter (get_org_filter) + explicit org_id, либо двухуровневая
     видимость по scope ('purchases'/'advance_reports'/'service_notes',
     get_visible_subsidy_ids) — ВЗАИМОИСКЛЮЧАЮЩИЕ ветки, как было;
  2. build_visibility_clause (иерархия/участие, Phase 28) + safety-net для
     org-lead'ов (закупки с assigned_user_id IS NULL);
  3. Purchase.status != 'split' — родительские записи разделённых закупок
     скрыты всегда (решение 21.09);
  4. exclude_hidden_payroll_purchases — право «Видеть ФОТ» (21.10.2026).

Что НЕ входит (контентные фильтры, не видимость): status='wishes' скрытие по
умолчанию для scope=purchases — это специфика РЕЕСТРА (OrdersView), значкам
потолка это решение не нужно (им важны только статусы из PRE_CONTRACT_STATUSES,
которые 'wishes' включают намеренно — см. purchase_ceiling_block.py).
"""
from sqlalchemy import and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_org_filter, ADMIN_ROLES
from app.auth.visibility import build_visibility_clause, get_visible_user_ids, get_visible_subsidy_ids
from app.models.purchase import Purchase
from app.models.subsidy import Subsidy
from app.models.user import User

_SCOPED_TABS = {"purchases", "advance_reports", "service_notes"}


def null_subsidy_org_clause(
    target_org_ids: list[int] | set[int],
    current_user: User,
    *,
    allow_unassigned: bool = False,
):
    """Условие принадлежности закупки с subsidy_id IS NULL орг-контуру.

    Сохраняет изоляцию между организациями: проверяет принадлежность
    assigned_user_id / reimbursement_user_id пользователям target_org_ids
    (или current_user.id, если его org_id входит в target_org_ids / не задан).
    При allow_unassigned=True разрешает assigned_user_id IS NULL только если
    reimbursement_user_id также не принадлежит чужой организации.
    """
    from sqlalchemy import select as _select

    org_users_sq = _select(User.id).where(User.org_id.in_(target_org_ids))
    user_clauses = [
        Purchase.assigned_user_id.in_(org_users_sq),
        Purchase.reimbursement_user_id.in_(org_users_sq),
    ]
    user_org_id = getattr(current_user, "org_id", None)
    if user_org_id is None or user_org_id in target_org_ids:
        user_clauses.append(Purchase.assigned_user_id == current_user.id)
        user_clauses.append(Purchase.reimbursement_user_id == current_user.id)
    if allow_unassigned:
        reimb_self_or_org = [
            Purchase.reimbursement_user_id.is_(None),
            Purchase.reimbursement_user_id.in_(org_users_sq),
        ]
        if user_org_id is None or user_org_id in target_org_ids:
            reimb_self_or_org.append(Purchase.reimbursement_user_id == current_user.id)
        user_clauses.append(
            and_(
                Purchase.assigned_user_id.is_(None),
                or_(*reimb_self_or_org),
            )
        )
    return and_(Purchase.subsidy_id.is_(None), or_(*user_clauses))


async def apply_purchase_visibility(
    q, current_user: User, db: AsyncSession, *, scope: str | None = None, org_id: int | None = None,
):
    """Применяет к select(Purchase)... фильтр видимости/scope/org — единый для
    list_purchases и ceiling-badges. Возвращает изменённый q (или [] -сигнал
    невозможен — вызывающий сам решает, что делать при org_id вне доступа,
    см. list_purchases)."""
    org_ids = get_org_filter(current_user)
    from app.models.user_subsidy_access import UserSubsidyAccess
    from sqlalchemy import select as _select
    granted_ids = set((await db.execute(
        _select(UserSubsidyAccess.subsidy_id).where(UserSubsidyAccess.user_id == current_user.id)
    )).scalars().all())
    needs_subsidy_join = org_ids is not None or org_id is not None
    if scope is not None and scope in _SCOPED_TABS and org_id is None:
        vis = await get_visible_subsidy_ids(current_user, db, scope)
        if vis is not None:
            q = q.outerjoin(Subsidy, Purchase.subsidy_id == Subsidy.id)
            if org_ids is not None:
                q = q.where(or_(
                    Subsidy.id.in_(vis),
                    null_subsidy_org_clause(org_ids, current_user, allow_unassigned=True),
                ))
            else:
                q = q.where(or_(Subsidy.id.in_(vis), Purchase.subsidy_id.is_(None)))
    else:
        if needs_subsidy_join:
            q = q.outerjoin(Subsidy, Purchase.subsidy_id == Subsidy.id)
            if org_id is not None:
                if org_ids is not None and org_id not in org_ids:
                    return None
                q = q.where(or_(
                    Subsidy.org_id == org_id,
                    null_subsidy_org_clause([org_id], current_user, allow_unassigned=False),
                ))
            elif org_ids is not None:
                q = q.where(or_(
                    Subsidy.org_id.in_(org_ids),
                    Subsidy.id.in_(granted_ids),
                    null_subsidy_org_clause(org_ids, current_user, allow_unassigned=False),
                ))
    clause = await build_visibility_clause(current_user, db, 'purchase')
    if clause is not None:
        vuids = await get_visible_user_ids(current_user, db)
        is_org_lead = (
            current_user.role in ADMIN_ROLES
            or (vuids is not None and len(vuids) > 1)
        )
        if is_org_lead:
            clause = or_(clause, Purchase.assigned_user_id.is_(None))
        q = q.where(clause)
    q = q.where(Purchase.status != "split")
    from app.services.payroll_visibility import exclude_hidden_payroll_purchases as _exclude_hidden_payroll_purchases
    q = await _exclude_hidden_payroll_purchases(q, current_user, db)
    return q
