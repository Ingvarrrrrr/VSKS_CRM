"""Phase 17: effective permission resolution + Depends factories.

Boolean-flip model (D-02): effective = overrides.get(key, role_permissions[role][key])
Superadmin bypass (D-05.3): always True, no DB queries.
Per-org (D-08): FK via user_org_access.id.
Per-subsidy (D-09): FK via user_subsidy_access.id.
"""
from typing import Optional
from fastapi import Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models.user import User
from app.models.user_org_access import UserOrgAccess
from app.models.permission import RolePermission
from app.auth.jwt import get_current_user

async def ensure_user_org_access(
    user_id: int, org_id: int, role: Optional[str], db: AsyncSession
) -> int:
    """Idempotent UPSERT into user_org_access.

    Returns the uoa.id. If row exists, updates role only if new role is provided
    and differs from existing. Creates row with given role if missing.
    Caller is responsible for committing the session.
    """
    existing = (await db.execute(
        select(UserOrgAccess).where(
            UserOrgAccess.user_id == user_id,
            UserOrgAccess.org_id == org_id,
        )
    )).scalar_one_or_none()
    if existing:
        if role is not None and existing.role != role:
            existing.role = role
        return existing.id
    new = UserOrgAccess(user_id=user_id, org_id=org_id, role=role)
    db.add(new)
    await db.flush()
    return new.id


async def remove_user_org_access(
    user_id: int, org_id: int, db: AsyncSession
) -> None:
    """Idempotent DELETE from user_org_access.

    Cascades to user_org_permission_overrides via FK ON DELETE CASCADE.
    Caller is responsible for committing the session.
    """
    existing = (await db.execute(
        select(UserOrgAccess).where(
            UserOrgAccess.user_id == user_id,
            UserOrgAccess.org_id == org_id,
        )
    )).scalar_one_or_none()
    if existing:
        await db.delete(existing)


async def get_owned_organization_ids(user_id: int, db: AsyncSession) -> list[int]:
    """Организации, хозяином которых числится user_id (Organization.owner_user_id).

    ЕДИНЫЙ источник расчёта «это последний хозяин аккаунта» (Правило №6).
    Аудит безопасности 2026-10-20 (поведенческий фаззинг, bt_b_owner): DELETE
    /api/users/{свой_id} вернул 204 и обнулил organizations.owner_user_id —
    аккаунт остался без хозяина. Вызывающий код (delete_user, update_user при
    смене role, remove_user_from_organization) использует этот хелпер, а не
    копирует запрос к Organization.owner_user_id."""
    from app.models.organization import Organization
    rows = (await db.execute(
        select(Organization.id).where(Organization.owner_user_id == user_id)
    )).scalars().all()
    return [int(x) for x in rows]


async def assert_not_last_account_owner(user_id: int, db: AsyncSession, *, action: str) -> None:
    """409 если user_id — хозяин хотя бы одной организации (owner_user_id):
    `action` нельзя совершить, пока владение не передано другому пользователю.
    Один хелпер на все пути той же дыры — см. get_owned_organization_ids."""
    if await get_owned_organization_ids(user_id, db):
        raise HTTPException(
            409,
            f"Это хозяин аккаунта — сначала передайте владение другому "
            f"пользователю, прежде чем {action}.",
        )


# B4 (2026-09-01): экшен-ключи, которые ОПАСНО вливать из пер-субсидийного
# гранта (user_subsidy_access) в ГЛОБАЛЬНЫЙ набор прав пользователя. Грант на
# ОДНУ субсидию не должен превращаться во власть над write-действиями во ВСЕХ
# организациях — раньше именно так и было: _subsidy_grant_keys() возвращал
# ключ, а _has_key_in_any_org()/require_action() пропускали пользователя
# в любой орге, где этот ключ вообще существовал в матрице.
# Точечная проверка "есть грант ИМЕННО на эту субсидию" остаётся рабочей —
# см. has_org_key(..., subsidy_id=...) и get_subsidy_effective(), они читают
# грант напрямую и НЕ используют эту константу.
# ВАЖНО: здесь только action-ключи (глаголы: .edit/.manage/.delete/.register).
# Ключи-ВКЛАДКИ (feo_categories, subsidies, wishes, purchases, ...) сюда
# добавлять НЕЛЬЗЯ — вкладка это ВИДИМОСТЬ, грант на субсидию обязан
# по-прежнему открывать пользователю нужные разделы меню и данные,
# иначе мы отбираем чтение вместо того, чтобы резать запись.
SUBSIDY_GRANT_NON_GLOBAL = {
    "feo_category.edit",
    "subsidy.edit",
    "user.manage",
    "contract.delete",
    "payment.register",
    # Корректировка утверждённой субсидии через проверку, волна 1 (2026-10-02):
    # тот же риск, что и у subsidy.edit выше — грант на ОДНУ субсидию не должен
    # давать право предлагать корректировки во ВСЕХ организациях.
    "subsidy.correct",
    # Копирование закупки в другую субсидию (app/services/purchase_transfer/,
    # задача «копирование закупок в другую субсидию»): грант на одну субсидию
    # не должен давать право копировать закупки В ЛЮБУЮ субсидию любой орги —
    # has_org_key проверяет его точечно по целевой subsidy_id.
    "purchase.copy_to_subsidy",
}


_ROLE_PRIORITY = {
    "superadmin": 6,
    "account_owner": 5,
    "admin": 4,
    "org_admin": 3,
    "manager": 2,
    "employee": 1,
}

ROLE_LABELS_RU = {
    "superadmin": "Суперадмин",
    "account_owner": "Владелец аккаунта",
    "admin": "Администратор аккаунта",
    "org_admin": "Администратор организации",
    "manager": "Менеджер",
    "employee": "Сотрудник",
}


def combine_role_rank(global_role: Optional[str], org_role: Optional[str]) -> str:
    """Единая точка "чья роль главнее" (Правило №6) — владелец 2026-09-15:
    эффективная роль = БОЛЕЕ ВЫСОКАЯ по рангу (_ROLE_PRIORITY) из глобальной
    роли и роли пользователя В ЭТОЙ ЖЕ организации. Раньше орг-роль ПОДМЕНЯЛА
    глобальную (org_role полностью перекрывал global_role), из-за чего
    account_owner с UOA org_admin в конкретной орге терял «Хозяина» и получал
    «Недостаточно прав» при настройке допусков в собственном аккаунте.

    ВАЖНО: комбинирует только global vs роль В ЭТОЙ ЖЕ орге — роли в ДРУГИХ
    организациях сюда не подмешиваются (сквозное повышение через чужую орг-роль
    убрано намеренно, см. Wave 3 / комментарий выше в _get_effective_simple).
    При обеих пустых — "employee" (потолок по умолчанию, никогда не unranked).
    """
    candidates = [r for r in (global_role, org_role) if r]
    if not candidates:
        return "employee"
    return max(candidates, key=lambda r: _ROLE_PRIORITY.get(r, 0))


async def _get_effective_simple(user: User, db: AsyncSession, org_id: Optional[int], include_subsidy_grants: bool = True) -> set:
    """Return effective key set for a single user WITHOUT hierarchy inheritance.

    Role resolution: if user_org_access.role is set for (user_id, org_id) it takes
    precedence over user.role; otherwise fallback to user.role.
    Per-org fallback (N-10): if user has no contour role (NULL) or no UOA for the
    active org, also scan ALL user_org_access rows and pick the highest-priority role.
    This ensures users managed via per-org role assignment (e.g. org_admin in ВСКС)
    receive correct tab/action permissions even when their contour user.role is NULL.
    Boolean-flip: base = {key for RP where role_name=effective_role and granted=True};
    then for each override row: granted=True -> add; granted=False -> discard.

    NOTE: Does NOT call get_visible_user_ids — safe to call from _get_effective loop.
    """
    # Модель A: UOA-роль — самодостаточный источник полномочий по орг, членство
    # (user_organizations) НЕ требуется. Полномочия ≠ трудоустройство.

    # Владелец (2026-10-06): «Владелец аккаунта может всё. Он один в аккаунте».
    # ЕДИНОЕ место, где account_owner (ГЛОБАЛЬНАЯ роль user.role, не орг-роль)
    # получает ВСЕ существующие tab_key + action_key — так же, как superadmin.
    # Персональные overrides (granted=False) и дефолты матрицы ролей (role_
    # permissions) НЕ ограничивают владельца: этот return стоит раньше, чем
    # матрица/overrides вообще читаются. has_org_key/require_tab/require_action/
    # _has_key_in_any_org все идут через _get_effective_simple (напрямую или
    # через _get_effective) — второй формулы «владелец = всё» в проекте нет.
    if user.role == "account_owner":
        # ИСПРАВЛЕНИЕ К1 (19.10.2026): «владелец = всё» ограничено контуром ЕГО
        # аккаунта, иначе владелец аккаунта Б получал все права в организации
        # аккаунта А просто передав её org_id в ручку. Контур — тот же
        # единственный источник, что в jwt.get_current_user (_contour_org_ids)
        # и visibility.get_account_contour_org_ids (Правило №6).
        if org_id is not None:
            from app.auth.visibility import compute_account_contour_org_ids
            contour = getattr(user, "_contour_org_ids", None)
            if contour is None:
                contour = await compute_account_contour_org_ids(db, user.org_id)
            else:
                contour = set(contour)
            if int(org_id) not in {int(x) for x in contour}:
                return set()
        from app.models.permission import PermissionTab, PermissionAction
        tab_keys = {r for r, in (await db.execute(select(PermissionTab.tab_key))).all()}
        action_keys = {r for r, in (await db.execute(select(PermissionAction.action_key))).all()}
        return tab_keys | action_keys

    # Step 0/0b: resolve effective role — see _resolve_role_for_org (единая
    # функция, Правило №6, владелец 2026-09-15: max(global, org_role) вместо
    # подмены глобальной роли орг-ролью).
    effective_role = await _resolve_role_for_org(user, db, org_id)

    # Step 1: base from role matrix with resolved role
    rp_rows = await db.execute(
        select(RolePermission).where(
            RolePermission.role_name == effective_role,
            RolePermission.granted == True,  # noqa: E712
        )
    )
    effective: set = {r.key for r in rp_rows.scalars()}

    # Step 2: apply per-org overrides.
    # 2026-10-14 (владелец, all_orgs_access): если у пары (user, org_id) нет
    # СВОИХ overrides — читаем overrides ОСНОВНОЙ орги вместо них (единый
    # источник решения — all_orgs_inheritance.inherited_overrides_source_org,
    # Правило №6). Своя роль (effective_role выше) наследованием НЕ
    # затрагивается, наследуются только boolean-flip ключи.
    if org_id:
        from app.auth.all_orgs_inheritance import org_overrides_map, inherited_overrides_source_org
        ov_map = await org_overrides_map(user.id, org_id, db)
        if not ov_map:
            source_org_id = await inherited_overrides_source_org(user, db, org_id)
            if source_org_id is not None:
                ov_map = await org_overrides_map(user.id, source_org_id, db)
        for key, granted in ov_map.items():
            if granted:
                effective.add(key)
            else:
                effective.discard(key)

    # Step 2b: union per-subsidy grant keys (поглощение по выданным субсидиям).
    # Применяется ДО потолка employee, чтобы admin.* из гранта тоже срезался.
    # include_subsidy_grants=False — для ОРГ-УРОВНЕВОГО гейтинга данных по вкладке
    # (get_tab_scoped_org_ids / org-default субсидий): субсидия-грант даёт доступ к
    # ДАННЫМ субсидии, а не к данным всей орг по вкладке, и не должен перекрывать
    # орг-override (revoke вкладки для орг). Per-субсидийный scope считается отдельно.
    if include_subsidy_grants:
        # B4: вычитаем SUBSIDY_GRANT_NON_GLOBAL — не даём точечному гранту на
        # ОДНУ субсидию превращаться в ГЛОБАЛЬНОЕ право (все орги). Точечная
        # проверка по subsidy_id (has_org_key) эту константу не трогает.
        effective |= (await _subsidy_grant_keys(user.id, db)) - SUBSIDY_GRANT_NON_GLOBAL

    # Жёсткий потолок: genuine employee (роль не повышена членским UOA) НЕ может
    # получить орг-админ вкладки admin.* (billing/roles/settings) даже через
    # персональные галки «Доступ». Требование: сотрудник = строго свой scope.
    if effective_role == 'employee':
        effective = {k for k in effective if not k.startswith('admin.')}

    return effective


async def _subsidy_grant_keys(user_id: int, db: AsyncSession) -> set:
    """UNION эффективных ключей по всем субсидия-грантам пользователя.
    Для каждого user_subsidy_access: base = role matrix грантовой роли,
    затем применяются user_subsidy_permission_overrides (grant→add, revoke→discard)."""
    from app.models.user_subsidy_access import UserSubsidyAccess, UserSubsidyPermissionOverride
    grants = (await db.execute(
        select(UserSubsidyAccess.id, UserSubsidyAccess.role).where(
            UserSubsidyAccess.user_id == user_id
        )
    )).all()
    if not grants:
        return set()
    keys: set = set()
    for (usa_id, grole) in grants:
        rp = (await db.execute(
            select(RolePermission.key).where(
                RolePermission.role_name == (grole or "employee"),
                RolePermission.granted == True,  # noqa: E712
            )
        )).scalars().all()
        eff = set(rp)
        ov = (await db.execute(
            select(UserSubsidyPermissionOverride.key, UserSubsidyPermissionOverride.granted).where(
                UserSubsidyPermissionOverride.user_subsidy_access_id == usa_id
            )
        )).all()
        for (k, g) in ov:
            if g:
                eff.add(k)
            else:
                eff.discard(k)
        keys |= eff
    return keys


# --- Phase: privilege-escalation guard (владелец, 2026-09-02) -------------
# Цыганов (org_admin) мог сам себе выдавать/запрещать допуски и даже
# назначить себе роль account_owner — эндпоинты permissions.py проверяли
# только require_tab("staff"), без иерархии «кто кого настраивает».
# Правило: настраивать допуски/роль пользователю можно, только если ты
# СТРОГО выше него по лестнице employee < manager < org_admin < admin <
# account_owner < superadmin, и НИКОГДА нельзя менять допуски самому себе
# (кроме superadmin — техническая SaaS-роль). Роль account_owner отдельно
# разрешено назначать только superadmin/account_owner (см. вызов в роутере).


async def _resolve_role_for_org(user: User, db: AsyncSession, org_id: Optional[int]) -> str:
    """ЕДИНАЯ async-точка резолва эффективной роли пользователя для (user, org_id)
    — источник истины для _get_effective_simple (Step 0/0b) И для рангового
    сравнения (get_user_rank / assert_can_manage_user_access). Правило №6:
    раньше это было продублировано в двух местах с разными формулами.

    Владелец 2026-09-15: эффективная роль = max(global_role, org_role) через
    combine_role_rank — БОЛЕЕ ВЫСОКАЯ по рангу из глобальной роли и роли
    пользователя В ЭТОЙ ЖЕ организации (раньше org_role полностью ПОДМЕНЯЛ
    global_role, что понижало account_owner с UOA org_admin в своей же орге).

    Step 0b (N-10 fallback, СОХРАНЁН как есть): если у пользователя вовсе нет
    глобальной роли И нет UOA-роли для ЭТОЙ орги — берём лучшую роль среди ВСЕХ
    его UOA-строк (по другим оргам). Cross-org elevation при НАЛИЧИИ глобальной
    роли или роли в этой орге не производится (Wave 3) — сквозное повышение
    через чужую орг-роль убрано намеренно, гейты вкладок/действий компенсируют
    это перебором орг (см. require_tab / _has_key_in_any_org).

    Возвращает "employee" (не None), если ничего не резолвится — пользователь
    никогда не должен считаться unranked/unmanageable.
    """
    global_role = user.role
    org_role: Optional[str] = None
    if org_id:
        uoa = (await db.execute(
            select(UserOrgAccess).where(
                UserOrgAccess.user_id == user.id,
                UserOrgAccess.org_id == org_id,
            )
        )).scalar_one_or_none()
        if uoa and uoa.role:
            org_role = uoa.role

    if not global_role and not org_role:
        uoa_rows = (await db.execute(
            select(UserOrgAccess.role).where(
                UserOrgAccess.user_id == user.id,
                UserOrgAccess.role.isnot(None),
            )
        )).scalars().all()
        if uoa_rows:
            org_role = max(uoa_rows, key=lambda r: _ROLE_PRIORITY.get(r, 0))

    return combine_role_rank(global_role, org_role)


async def get_user_rank(user: User, db: AsyncSession, org_id: Optional[int] = None) -> int:
    """Numeric rank (see _ROLE_PRIORITY) used to decide 'who can configure whom'."""
    role = await _resolve_role_for_org(user, db, org_id)
    return _ROLE_PRIORITY.get(role, 1)


async def assert_can_manage_user_access(
    current_user: User,
    target_user_id: int,
    db: AsyncSession,
    org_id: Optional[int] = None,
) -> None:
    """403 if current_user is not allowed to edit target_user's permissions/role.

    - superadmin bypasses (technical SaaS role), включая правку допусков
      account_owner.
    - account_owner (владелец 2026-10-06, «владелец аккаунта может всё»)
      bypasses ранговую проверку И self-edit guard целиком — настраивает
      допуски любого сотрудника и самого себя, ЕДИНСТВЕННОЕ исключение —
      superadmin (техническая SaaS-роль, её не трогает никто кроме неё самой).
    - Для всех остальных ролей: editing your own access is always forbidden
      (self-escalation/self-lockout guard, in BOTH directions — see
      SELF_LOCKOUT_PROTECTED_KEYS in permissions.py router for the narrower
      legacy check this supersedes), а чужое — только если ранг actor'а
      СТРОГО выше ранга target'а.
    """
    if current_user.role == "superadmin":
        return
    if current_user.role == "account_owner":
        target_user = await db.get(User, target_user_id)
        if target_user is not None and target_user.role == "superadmin":
            raise HTTPException(403, "Нельзя менять допуски суперадмина.")
        # ИСПРАВЛЕНИЕ К1 (19.10.2026): «владелец аккаунта может всё» — но
        # только СВОЕГО аккаунта. Без этой проверки владелец аккаунта Б мог
        # редактировать допуски сотрудника аккаунта А по одному known id.
        if target_user is not None:
            await assert_target_in_owner_account(current_user, target_user, db)
        return
    # account_owner обработан выше и сюда никогда не доходит — is_self здесь
    # всегда означает ОБЫЧНОГО пользователя, редактирующего самого себя,
    # что запрещено без исключений.
    is_self = target_user_id == current_user.id
    if is_self:
        raise HTTPException(
            403,
            "Нельзя менять свои собственные допуски. Обратитесь к владельцу аккаунта.",
        )
    target_user = await db.get(User, target_user_id)
    if target_user is None:
        raise HTTPException(404, "Пользователь не найден")

    # Аудит безопасности 2026-10-20: для НЕ-account_owner/superadmin здесь
    # была ТОЛЬКО ранговая проверка роли (ниже) — она не знает об аккаунтах.
    # admin аккаунта А мог редактировать override/роль/доступ к субсидии
    # пользователя аккаунта Б, если ранг target'а оказывался ниже ранга
    # actor'а. Контур — тот же канонический get_account_contour_org_ids, что
    # и в assert_target_in_owner_account (Правило №6, второй механизм не
    # заводим). 404, не 403 — не раскрываем сам факт существования чужого
    # пользователя.
    await assert_target_user_visible(current_user, target_user, db)

    actor_rank = await get_user_rank(current_user, db, org_id)
    target_role_name = await _resolve_role_for_org(target_user, db, org_id)
    target_rank = _ROLE_PRIORITY.get(target_role_name, 1)
    if actor_rank <= target_rank:
        target_label = ROLE_LABELS_RU.get(target_role_name, target_role_name)
        raise HTTPException(
            403,
            f"Недостаточно прав: настраивать допуски пользователя с ролью "
            f"«{target_label}» — эта роль равна вашей или выше. Обратитесь "
            "к владельцу аккаунта.",
        )


async def assert_target_in_owner_account(
    current_user: User, target_user: User, db: AsyncSession
) -> None:
    """403 если target_user не относится к аккаунту current_user (account_owner).

    Баг 2026-10-14: PATCH /api/users/{id} сравнивал user.org_id ==
    current_user.org_id напрямую — но у account_owner в контуре аккаунта
    может быть НЕСКОЛЬКО организаций (дерево Organization.root_org_id), а у
    target_user может не быть org_id, совпадающего с primary-оргой owner'а,
    хотя сотрудник числится в одной из дочерних организаций аккаунта (через
    user.org_id или доп. допуск UserOrgAccess). Орги target: {target_user.org_id}
    ∪ org_id из UserOrgAccess этого пользователя. Аккаунт owner считается
    ЕДИНСТВЕННЫМ каноническим расчётом контура — visibility.compute_account_
    contour_org_ids (Правило №6, не дублировать логику дерева организаций).

    С 19.10.2026 (исправление К1) jwt.get_current_user уже заполняет
    _contour_org_ids и для account_owner, поэтому get_account_contour_org_ids
    тоже можно было бы использовать — здесь оставлен прямой вызов
    compute_account_contour_org_ids, чтобы не зависеть от наличия кэша на
    объекте current_user (например, если вызвано не из обычного request-флоу).

    Если current_user не account_owner — no-op, вызывающий код сам решает,
    когда её вызывать. Если у target нет ни одной орги — разрешить (сотрудник
    без организации не считается чужим).
    """
    if current_user.role != "account_owner":
        return
    from app.auth.visibility import compute_account_contour_org_ids
    target_org_ids: set[int] = set()
    if target_user.org_id:
        target_org_ids.add(target_user.org_id)
    uoa_org_ids = (await db.execute(
        select(UserOrgAccess.org_id).where(UserOrgAccess.user_id == target_user.id)
    )).scalars().all()
    target_org_ids.update(int(x) for x in uoa_org_ids)
    if not target_org_ids:
        return
    account_org_ids = await compute_account_contour_org_ids(db, current_user.org_id)
    if not (target_org_ids & account_org_ids):
        raise HTTPException(
            403, "Сотрудник не относится к организациям вашего аккаунта"
        )


async def assert_target_user_visible(
    current_user: User, target_user: User, db: AsyncSession
) -> None:
    """404 если target_user вне контура аккаунта current_user.

    Аудит безопасности 2026-10-20 (поведенческий фаззинг + ручная проверка):
    GET/PATCH/DELETE /api/users/{id} и соседи с тем же `{user_id}`/`{uid}`
    (фото, скан-удостоверения, учётки площадок, членство в организациях,
    оклад, подчинённые) были защищены ТОЛЬКО `require_action('user.manage')`
    / `require_tab('staff')` — эти проверки отвечают «есть ли у actor'а вообще
    такое право хоть где-то», а не «принадлежит ли ИМЕННО ЭТОТ target тому же
    аккаунту». admin/account_owner/org_admin ЛЮБОГО аккаунта могли читать и
    писать карточку чужого пользователя по известному id.

    Один канонический контур — get_account_contour_org_ids (тот же расчёт,
    что в assert_target_in_owner_account/assert_can_manage_user_access,
    Правило №6: второй механизм не заводим). superadmin — без ограничений;
    сам себе — всегда можно (самообслуживание). 404, не 403 — не раскрываем
    факт существования чужого пользователя (тот же принцип, что
    app.auth.object_visibility)."""
    if current_user.role == "superadmin" or current_user.id == target_user.id:
        return
    target_org_ids: set[int] = set()
    if target_user.org_id:
        target_org_ids.add(target_user.org_id)
    uoa_org_ids = (await db.execute(
        select(UserOrgAccess.org_id).where(UserOrgAccess.user_id == target_user.id)
    )).scalars().all()
    target_org_ids.update(int(x) for x in uoa_org_ids)
    if not target_org_ids:
        return
    from app.auth.visibility import get_account_contour_org_ids
    account_org_ids = await get_account_contour_org_ids(current_user, db)
    if not (target_org_ids & account_org_ids):
        raise HTTPException(404, "Пользователь не найден")


def assert_all_orgs_access_assignable(current_user: User) -> None:
    """403 если current_user не вправе ВКЛЮЧИТЬ all_orgs_access другому
    пользователю (доступ ко всем организациям аккаунта, роль не меняется).

    Аудит безопасности 2026-10-20: ни create_user (POST /api/users/), ни
    update_user (PATCH /api/users/{id}) не проверяли, кто вправе выставить
    этот флаг — all_orgs_access=True в теле запроса от кого угодно с правом
    user.manage (напр. менеджер) давало доступ ко ВСЕМ организациям аккаунта.
    В проекте нет отдельного правила для ЭТОГО конкретного флага (грепнуто
    all_orgs_access по routers/auth — есть только потребители флага, не
    проверка, кто его ставит) — по умолчанию ограничиваем той же парой ролей,
    что управляет назначением account_owner (assert_role_assignable, Правило
    №6: не вводим третью формулу «кто может что-то максимально привилегированное»).
    Единая точка для ОБОИХ путей (create_user и update_user)."""
    if current_user.role not in ("superadmin", "account_owner"):
        raise HTTPException(
            403,
            "Доступ ко всем организациям аккаунта (all_orgs_access) может "
            "включить только владелец аккаунта. Обратитесь к владельцу аккаунта.",
        )


def assert_role_assignable(current_user: User, new_role: str) -> None:
    """403 если current_user не вправе НАЗНАЧИТЬ роль new_role кому-либо.

    Единственное текущее правило (Правило №6 — было продублировано текстом в
    routers/permissions.py PATCH .../role): роль account_owner («Владелец
    аккаунта») вправе назначать только superadmin или действующий
    account_owner — иначе org_admin/admin мог бы сам себе или кому угодно
    выдать самый высокий пользовательский ранг.

    Вызывается ОБОИМИ путями назначения роли: routers/permissions.py PATCH
    /users/{id}/role (орг-роль в user_org_access) И routers/users.py PATCH
    /api/users/{id} (глобальная user.role) — до этой правки второй путь
    вообще не проверял, кто вправе выдать account_owner (дыра в правах).
    Проверки ранга/self-edit — отдельно, см. assert_can_manage_user_access.
    """
    if new_role == "account_owner" and current_user.role not in ("superadmin", "account_owner"):
        raise HTTPException(
            403,
            "Роль «Владелец аккаунта» может назначить только действующий владелец аккаунта.",
        )


def split_new_user_role(role: str) -> tuple[str, str]:
    """Разбивает выбранную при создании роль на (глобальная роль User.role,
    орг-роль UserOrgAccess.role) — Правило №6, единая точка для create_user
    (routers/users.py) и импорта (routers/users_import.py).

    org_admin — РОЛЬ ВНУТРИ ОДНОЙ организации (не глобальная, см. _ROLE_PRIORITY/
    ROLE_LABELS_RU выше): User.role='employee', а в UOA той орги, куда создаём
    сотрудника, — role='org_admin'. Остальные роли (employee/manager/admin/
    account_owner) — как раньше, одна и та же роль в оба места.
    """
    if role == "org_admin":
        return ("employee", "org_admin")
    return (role, role)


async def assert_new_user_role_allowed(
    current_user: User, role: str, org_id: Optional[int], db: AsyncSession
) -> None:
    """403/400 если current_user не вправе создать сотрудника с ролью `role`
    в организации org_id. Единая точка для create_user и импорта (Правило №6).

    - Неизвестная роль (не из _ROLE_PRIORITY, либо 'superadmin' — служебная
      SaaS-роль, её через эти формы не назначить) → 400 с перечнем допустимых
      русских названий.
    - account_owner — только superadmin/действующий account_owner, см.
      assert_role_assignable (общее правило для ВСЕХ путей назначения роли).
    - ЛЮБАЯ роль (аудит безопасности 2026-10-20 — дыра: раньше ранговая
      проверка стояла только у org_admin, менеджер (ранг 2) с правом
      user.manage мог без единой проверки создать 'admin' (ранг 4)):
      назначить роль можно только если ранг actor'а В ЭТОЙ орге
      (get_user_rank) ≥ рангу назначаемой роли (_ROLE_PRIORITY). superadmin
      проходит сам — его ранг (6) выше любой роли, назначаемой через эту
      форму, отдельной строки-обхода не требуется.
    """
    if role == "superadmin" or role not in _ROLE_PRIORITY:
        allowed_labels = ", ".join(
            ROLE_LABELS_RU[r] for r in ("account_owner", "admin", "org_admin", "manager", "employee")
        )
        raise HTTPException(400, f"Недопустимая роль. Допустимые роли: {allowed_labels}")
    assert_role_assignable(current_user, role)
    actor_rank = await get_user_rank(current_user, db, org_id)
    target_rank = _ROLE_PRIORITY[role]
    if actor_rank < target_rank:
        target_label = ROLE_LABELS_RU.get(role, role)
        raise HTTPException(
            403,
            f"Недостаточно прав: назначить роль «{target_label}» может только "
            "пользователь с таким рангом или выше. Обратитесь к владельцу аккаунта.",
        )


async def get_subsidy_effective(user_id: int, subsidy_id: int, db: AsyncSession) -> Optional[set]:
    """Эффективный набор ключей (листы+действия) для одной субсидии-гранта.
    None если у пользователя нет гранта на эту субсидию."""
    from app.models.user_subsidy_access import UserSubsidyAccess, UserSubsidyPermissionOverride
    grant = (await db.execute(
        select(UserSubsidyAccess).where(
            UserSubsidyAccess.user_id == user_id,
            UserSubsidyAccess.subsidy_id == subsidy_id,
        )
    )).scalar_one_or_none()
    if grant is None:
        return None
    rp = (await db.execute(
        select(RolePermission.key).where(
            RolePermission.role_name == (grant.role or "employee"),
            RolePermission.granted == True,  # noqa: E712
        )
    )).scalars().all()
    eff = set(rp)
    ov = (await db.execute(
        select(UserSubsidyPermissionOverride.key, UserSubsidyPermissionOverride.granted).where(
            UserSubsidyPermissionOverride.user_subsidy_access_id == grant.id
        )
    )).all()
    for (k, g) in ov:
        if g:
            eff.add(k)
        else:
            eff.discard(k)
    return eff


async def _get_effective(user: User, db: AsyncSession, org_id: Optional[int]) -> set:
    """Return effective key set (tabs + actions, undifferentiated) — "поглощение".

    Phase 28-Ext (5736ba3) / Phase 26-AA (revert после фидбека пользователя):
    "Иерархия > роли" — пользователь наследует UNION прав ВСЕХ подчинённых через
    UserHierarchy. То есть если ты ставишь задачи admin'у — ты получаешь его tabs.
    Если ставишь задачи superadmin'у — получаешь SaaS-уровень.

    Бизнес-семантика: «он наследует все умения тех, кому ставит задачи».
    Pluton-стиль владения: руководитель видит то же что и подчинённый.

    Лессон: Phase 26-P (7da566a) убирал UNION чтобы ограничить UI Лягину,
    но это слом business model — иерархия должна давать поглощение.

    Если в visible_uids есть SaaS-юзер (superadmin/account_owner) — добавляем
    также все ключи (через role matrix этого SaaS-уровня).
    """
    effective = await _get_effective_simple(user, db, org_id)

    from app.auth.visibility import get_visible_user_ids
    visible = await get_visible_user_ids(user, db)
    if visible is None:
        # User сам SaaS — _get_effective_simple уже даёт ему максимум
        return effective
    for sub_uid in visible - {user.id}:
        sub_user = await db.get(User, sub_uid)
        if sub_user:
            effective |= await _get_effective_simple(sub_user, db, org_id)
    return effective


# Phase 26-AA: оставлен alias для обратной совместимости (visibility.py использовал)
_get_effective_with_inheritance = _get_effective


async def get_effective_tabs(
    user: User, db: AsyncSession, org_id: Optional[int] = None
) -> set:
    """Alias kept for readability - same resolution for tabs and actions."""
    return await _get_effective(user, db, org_id)


async def get_effective_actions(
    user: User, db: AsyncSession, org_id: Optional[int] = None
) -> set:
    return await _get_effective(user, db, org_id)


def _active_org(user: User) -> Optional[int]:
    return getattr(user, "_active_org_id", None) or user.org_id


async def _has_key_in_any_org(user: User, db: AsyncSession, key: str) -> bool:
    """Гейт-проверка: ключ есть в эффективных правах хотя бы одной доступной орги
    (активная + все UOA-орги). Пер-орг роль без cross-org elevation (Wave 3) —
    поэтому гейт перебирает орги, а данные скоупятся per-org в эндпоинтах."""
    candidates: list = []
    active = _active_org(user)
    if active:
        candidates.append(active)
    for oid in (getattr(user, "_uoa_org_ids", None) or []):
        if oid not in candidates:
            candidates.append(oid)
    if not candidates:
        candidates = [None]
    for oid in candidates:
        if key in await _get_effective(user, db, oid):
            return True
    return False


async def has_org_key(
    user: User, db: AsyncSession, org_id: Optional[int], key: str,
    subsidy_id: Optional[int] = None,
) -> bool:
    """Орг-осознанная проверка права для КОНКРЕТНОЙ орги операции (Wave 3).

    Орг-роль даёт власть только в своей орге: ключ должен быть эффективен именно
    для org_id (UOA-роль этой орги или глобальная роль + орг-overrides).

    Решение 2026-07-06: write-права НЕ наследуются по иерархии «ставлю задачи»
    (в отличие от видимости/вкладок в _get_effective) — иерархическое поглощение
    даёт только read. Менять можно лишь там, где есть собственная роль или
    персональный грант на конкретную субсидию (subsidy_id).

    account_owner здесь НЕ проверяется отдельной строкой (Правило №6, владелец
    2026-10-06) — весь набор ключей он уже получает из _get_effective_simple
    (единственное место, где считается "владелец = всё", см. комментарий там);
    следующая строка пропускает его сама, без второй формулы."""
    if user.role == "superadmin":
        return True
    if key in await _get_effective_simple(user, db, org_id, include_subsidy_grants=False):
        return True
    if subsidy_id is not None:
        sub_eff = await get_subsidy_effective(user.id, subsidy_id, db)
        if sub_eff and key in sub_eff:
            return True
    return False


def require_tab(tab_key: str):
    """FastAPI Depends factory. 403 if tab_key not in effective; bypass superadmin."""
    async def checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ):
        if user.role == "superadmin":
            return user
        if not await _has_key_in_any_org(user, db, tab_key):
            raise HTTPException(status_code=403, detail="Доступ запрещён")
        return user

    return checker


def require_action(action_key: str):
    """FastAPI Depends factory. 403 if action_key not in effective; bypass superadmin."""
    async def checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ):
        if user.role == "superadmin":
            return user
        if not await _has_key_in_any_org(user, db, action_key):
            raise HTTPException(status_code=403, detail="Действие запрещено")
        return user

    return checker


async def can_manage_purchase(user, purchase, db) -> bool:
    """27.4-09: True если user имеет право управлять данной закупкой.

    Правила:
    - superadmin → всегда
    - Любой user → если он автор авансового отчёта (purchase_method='advance' AND reimbursement_user_id == user.id)
    - admin/org_admin/manager/account_owner → если tab 'purchases' есть хоть в одной орге (any-org, как у bulk-delete)
    - employee → только свои авансовые отчёты (см. выше)
    """
    if not purchase:
        return False
    from app.auth.jwt import OWNER_ROLES
    if user.role in OWNER_ROLES:
        return True
    # Owner авансового — всегда
    if (getattr(purchase, 'purchase_method', None) == 'advance'
            and getattr(purchase, 'reimbursement_user_id', None) == user.id):
        return True
    # Manager+ с tab 'purchases' — any-org, как в require_tab('purchases') у bulk-delete.
    # Иначе per-row удаление давало 403, когда активная орга не совпадает
    # с оргой, где у пользователя есть 'purchases' (bulk при этом работал).
    if user.role in ('admin', 'org_admin', 'manager', 'account_owner'):
        if await _has_key_in_any_org(user, db, 'purchases'):
            return True
    return False
