from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.jwt import get_current_user, require_superadmin, require_role, OWNER_ROLES
from app.database import get_db
from app.models.organization import Organization
from app.models.user import User
from app.schemas.schemas import OrganizationCreate, OrganizationOut, RegisterRequest, UserOut
from app.services.org_mutations import (
    CONSENT_VERSION_MISSING_MESSAGE,
    auto_link_contractor_by_inn as _auto_link_contractor_by_inn,
    create_org_record,
    merge_org_with_contractor as _merge_org_with_contractor,
    register_user_and_org,
    update_org_record,
)
from app.services.org_requisites import org_requisites

router = APIRouter(tags=["organizations"])


@router.post("/api/register", response_model=UserOut, status_code=201)
async def register(data: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)):
    """Public endpoint: create org + first org_admin. Sends verification email."""
    return await register_user_and_org(data, request, db)


@router.get("/api/verify-email")
async def verify_email(token: str, db: AsyncSession = Depends(get_db)):
    """Public: verify email token, then redirect to /login?verified=1"""
    user = (await db.execute(
        select(User).where(User.email_verification_token == token)
    )).scalar_one_or_none()
    if not user:
        raise HTTPException(400, "Ссылка недействительна или уже использована")
    user.is_email_confirmed = True
    user.email_verification_token = None
    await db.commit()
    return RedirectResponse(url="/login?verified=1")


@router.get("/api/organizations/my", response_model=List[OrganizationOut])
async def my_organizations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """account_owner: список всех org своего контура с числом пользователей."""
    if current_user.role not in OWNER_ROLES:
        raise HTTPException(403, "Недостаточно прав")
    base_q = select(Organization).options(selectinload(Organization.contractor))
    if current_user.role == 'superadmin':
        orgs = (await db.execute(base_q.order_by(Organization.name))).scalars().all()
    else:
        orgs = (await db.execute(
            base_q
            .where(Organization.owner_user_id == current_user.id)
            .order_by(Organization.name)
        )).scalars().all()
    result = []
    for org in orgs:
        uc = (await db.execute(select(func.count()).where(User.org_id == org.id))).scalar() or 0
        result.append(_merge_org_with_contractor(org, user_count=uc))
    return result


@router.get("/api/organizations/accounts")
async def list_accounts(
    db: AsyncSession = Depends(get_db),
    _=Depends(require_superadmin()),
):
    """2026-09-01: список аккаунтов (головных организаций, root_org_id IS NULL)
    для выпадающего списка «Аккаунт» в форме создания организации суперадмином —
    см. app/services/org_account_resolution.py. Только superadmin: обычный
    account_owner создаёт org исключительно в своём контуре, без выбора."""
    roots = (await db.execute(
        select(Organization.id, Organization.name)
        .where(Organization.root_org_id.is_(None))
        .order_by(Organization.name)
    )).all()
    return [{"id": r.id, "name": r.name} for r in roots]


@router.get("/api/organizations/assignable", response_model=List[OrganizationOut])
async def assignable_organizations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Орг, в которые current_user может создавать/добавлять сотрудников.

    Совпадает с бэкенд-гейтом create_user (get_org_filter): своя орг + UOA +
    контур + управляемые орг (ManagerOrganization, «ставит задачи организации»).
    SaaS-роли (superadmin/account_owner) → все орг. Нужен фронту, чтобы менеджер,
    управляющий несколькими орг (напр. Маркодеева → ВСКС + Донецкое), мог выбрать
    целевую орг при добавлении сотрудника, а не был жёстко привязан к своей.
    """
    # ИСПРАВЛЕНИЕ К1 (QA-итерация 2, 19.10.2026): локальная копия «superadmin/
    # account_owner = все орг» отдавала владельцу аккаунта Б ВСЕ организации
    # ВСЕХ аккаунтов (23 орг, включая чужие 1/5/34222). Единственный источник —
    # owner_scope_org_ids (None только для superadmin, иначе контур аккаунта).
    from app.auth.visibility import owner_scope_org_ids
    base_q = select(Organization).options(selectinload(Organization.contractor)).order_by(Organization.name)
    scope = await owner_scope_org_ids(current_user, db)
    if scope is None:
        orgs = (await db.execute(base_q)).scalars().all()
    else:
        from app.auth.jwt import get_org_filter
        allowed = set(get_org_filter(current_user) or []) | scope
        if not allowed:
            return []
        orgs = (await db.execute(base_q.where(Organization.id.in_(allowed)))).scalars().all()
    result = []
    for org in orgs:
        uc = (await db.execute(select(func.count()).where(User.org_id == org.id))).scalar() or 0
        result.append(_merge_org_with_contractor(org, user_count=uc))
    return result


@router.get("/api/organizations/me")
async def get_my_org(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not current_user.org_id:
        return {"id": None, "name": "Суперадмин", "is_active": True}
    org = await db.get(Organization, current_user.org_id)
    if not org:
        raise HTTPException(404, "Организация не найдена")
    return {"id": org.id, "name": org.name, "is_active": org.is_active}


@router.post("/api/organizations/", response_model=OrganizationOut, status_code=201)
async def create_organization(
    data: OrganizationCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Superadmin: создать любую org. account_owner: добавить дочернюю org к своему контуру."""
    return await create_org_record(data, request, db, current_user)


@router.get("/api/organizations/", response_model=List[OrganizationOut])
async def list_organizations(
    search: Optional[str] = Query(None),
    active_only: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # 29.3-a5: GET LIST доступен любому залогиненному (нужен для dropdown'ов
    # «Владелец/Эксплуатат» во VehicleListView, VehicleDetailView, StaffView,
    # а также каталог имён organizations в useStaffOrganizations.ts).
    # Раньше был require_superadmin → admin получал 403, ломая UI dropdown'ы.
    # ИСПРАВЛЕНИЕ К1 (QA-итерация 3, 19.10.2026): «доступен любому» отдавал
    # организации ВСЕХ аккаунтов (ИНН/адрес/подписант/банк. реквизиты) —
    # теперь ограничено контуром аккаунта пользователя (owner_scope_org_ids,
    # None только для superadmin — единственный источник, тот же, что К1 в
    # остальных 54 местах). Dropdown'ы ТС/штата работают внутри своего
    # аккаунта — им чужих организаций и не требовалось.
    from app.auth.visibility import owner_scope_org_ids
    scope = await owner_scope_org_ids(current_user, db)
    q = select(Organization).options(selectinload(Organization.contractor))
    if scope is not None:
        q = q.where(Organization.id.in_(scope))
    if search:
        like = f"%{search}%"
        q = q.where(
            Organization.name.ilike(like) |
            Organization.full_name.ilike(like) |
            Organization.inn.ilike(like)
        )
    if active_only:
        q = q.where(Organization.is_active == True)
    q = q.order_by(Organization.name)
    orgs = (await db.execute(q)).scalars().all()
    result = []
    for org in orgs:
        count_q = await db.execute(select(func.count()).where(User.org_id == org.id))
        user_count = count_q.scalar() or 0
        result.append(_merge_org_with_contractor(org, user_count=user_count))
    return result


@router.put("/api/organizations/{org_id}", response_model=OrganizationOut)
async def update_organization(
    org_id: int,
    data: OrganizationCreate,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role('superadmin', 'admin', 'account_owner')),
):
    return await update_org_record(org_id, data, db)


@router.patch("/api/organizations/{org_id}/color")
async def update_organization_color(
    org_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role('superadmin', 'admin', 'account_owner')),
):
    """Phase 30.6: лёгкий endpoint только для смены цвета орг.
    Body: {"color": "#1976d2" | null, "force": false}
    Используется color-picker'ом в HierarchyView чтобы цвет сохранялся в БД
    и был консистентен между Hierarchy / StaffView / другими браузерами.

    Phase 30.6b: каждый цвет должен быть уникален между орг. Если запрошенный
    цвет уже занят другой орг — 409 COLOR_TAKEN с указанием какая орг владелец.
    Передать `force: true` чтобы всё равно сохранить (override).
    """
    color = body.get('color')
    force = bool(body.get('force'))
    if color is not None and not isinstance(color, str):
        raise HTTPException(422, "color должен быть строкой hex или null")
    if color and (not color.startswith('#') or len(color) not in (4, 7)):
        raise HTTPException(422, "color должен быть hex #RGB или #RRGGBB")
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Организация не найдена")

    # Phase 30.6b: проверка уникальности цвета (case-insensitive)
    if color and not force:
        normalized = color.lower()
        conflict = (await db.execute(
            select(Organization).where(
                Organization.id != org_id,
                func.lower(Organization.color) == normalized,
            )
        )).scalars().first()
        if conflict:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "COLOR_TAKEN",
                    "message": f"Цвет {color} уже используется организацией «{conflict.name}». Выберите другой цвет или передайте force=true чтобы заменить.",
                    "conflict_org_id": conflict.id,
                    "conflict_org_name": conflict.name,
                },
            )

    org.color = color or None
    await db.commit()
    return {"id": org.id, "color": org.color}


@router.patch("/api/organizations/{org_id}/toggle-active")
async def toggle_org_active(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _=Depends(require_role('superadmin', 'admin', 'account_owner')),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Организация не найдена")
    # ИСПРАВЛЕНИЕ К1 (19.10.2026): require_role пропускал любого account_owner
    # на ЛЮБУЮ организацию по id — владелец аккаунта Б мог выключить/включить
    # «ВСКС» аккаунта А. Видимость по id = видимость в списке (get_org_filter).
    if current_user.role != 'superadmin':
        from app.auth.jwt import get_org_filter
        visible = get_org_filter(current_user)
        if visible is not None and org_id not in visible:
            raise HTTPException(404, "Организация не найдена")
    org.is_active = not org.is_active
    await db.commit()
    return {"id": org.id, "is_active": org.is_active}


@router.get("/api/organizations/{org_id}", response_model=OrganizationOut)
async def get_organization(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """27.4-03: получить одну Organization по id — доступно любому authenticated.
    Нужно для preview Заказчика в CreateOrderView (раньше employee получал 403 на /organizations/).
    Visibility: superadmin → любая; иначе только org_id ∈ visible_orgs пользователя."""
    res = await db.execute(
        select(Organization)
        .options(selectinload(Organization.contractor))
        .where(Organization.id == org_id)
    )
    org = res.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Организация не найдена")
    if current_user.role != 'superadmin':
        # ИСПРАВЛЕНИЕ К1 (19.10.2026): account_owner больше не обходит эту
        # проверку — get_org_filter теперь сам ограничивает его контуром
        # своего аккаунта (единственный источник — compute_account_contour_org_ids).
        from app.auth.jwt import get_org_filter
        visible = get_org_filter(current_user)
        if visible is not None and org_id not in visible:
            raise HTTPException(404, "Организация не найдена")
    uc = (await db.execute(select(func.count()).where(User.org_id == org.id))).scalar() or 0
    return _merge_org_with_contractor(org, user_count=uc)


@router.post("/api/organizations/{org_id}/signatory-to-staff")
async def materialize_signatory_as_staff(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """«Ответственный исполнитель» закупки обязан быть штатом организации
    субсидии (Правило владельца, 28.10.2026 — см. docstring
    app.services.service_note_people). Если у организации ещё нет ни одного
    сотрудника, но в её карточке (из ЕГРЮЛ) указан подписант — делаем его
    сотрудником без входа в систему (см. docstring
    app.services.signatory_staff.get_or_create_signatory_staff_user), чтобы
    его можно было выбрать. Та же видимость орг, что у get_organization выше.
    """
    res = await db.execute(
        select(Organization).options(selectinload(Organization.contractor)).where(Organization.id == org_id)
    )
    org = res.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Организация не найдена")
    if current_user.role != 'superadmin':
        from app.auth.jwt import get_org_filter
        visible = get_org_filter(current_user)
        if visible is not None and org_id not in visible:
            raise HTTPException(404, "Организация не найдена")

    c = getattr(org, 'contractor', None)
    req = org_requisites(org, c)
    last, first, middle = req['signatory_last_name'], req['signatory_first_name'], req['signatory_middle_name']
    if not (last or first):
        raise HTTPException(422, "В карточке организации не указан подписант (ФИО руководителя)")

    from app.services.signatory_staff import get_or_create_signatory_staff_user
    user = await get_or_create_signatory_staff_user(
        db, org_id, last, first, middle, position=req['signatory_position'],
    )
    await db.commit()
    return {"id": user.id, "full_name": user.full_name, "position": user.position}


@router.get("/api/organizations/{org_id}/delete-impact")
async def organization_delete_impact(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _=Depends(require_role('superadmin', 'admin', 'account_owner')),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Организация не найдена")
    # ИСПРАВЛЕНИЕ К1 (19.10.2026) — см. toggle_org_active выше.
    if current_user.role != 'superadmin':
        from app.auth.jwt import get_org_filter
        visible = get_org_filter(current_user)
        if visible is not None and org_id not in visible:
            raise HTTPException(404, "Организация не найдена")
    from app.models.user import User as _U
    from app.models.user_organization import UserOrganization as _UO
    from app.models.department import Department as _D
    from app.models.subsidy import Subsidy as _S
    primary_users = (await db.execute(select(_U).where(_U.org_id == org_id, _U.role != 'superadmin'))).scalars().all()
    uo_user_ids = (await db.execute(select(_UO.user_id).where(_UO.org_id == org_id))).scalars().all()
    emp_ids = {u.id for u in primary_users} | set(uo_user_ids)
    employees = []
    if emp_ids:
        rows = (await db.execute(select(_U).where(_U.id.in_(emp_ids)))).scalars().all()
        employees = [{"id": u.id, "full_name": u.full_name, "username": u.username, "role": u.role} for u in rows]
    dept_count = (await db.execute(select(func.count()).select_from(_D).where(_D.org_id == org_id))).scalar() or 0
    subsidy_count = (await db.execute(select(func.count()).select_from(_S).where(_S.org_id == org_id))).scalar() or 0
    return {
        "org_id": org_id,
        "org_name": org.name,
        "employee_count": len(employees),
        "employees": employees,
        "department_count": int(dept_count),
        "subsidy_count": int(subsidy_count),
        "has_dependencies": bool(employees or dept_count or subsidy_count),
    }


@router.delete("/api/organizations/{org_id}", status_code=204)
async def delete_organization(
    org_id: int,
    force: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    _=Depends(require_role('superadmin', 'admin', 'account_owner')),
):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Организация не найдена")
    if not force:
        from app.models.user import User as _U
        from app.models.user_organization import UserOrganization as _UO
        from app.models.department import Department as _D
        from app.models.subsidy import Subsidy as _S
        emp = (await db.execute(select(func.count()).select_from(_U).where(_U.org_id == org_id, _U.role != 'superadmin'))).scalar() or 0
        emp += (await db.execute(select(func.count()).select_from(_UO).where(_UO.org_id == org_id))).scalar() or 0
        depts = (await db.execute(select(func.count()).select_from(_D).where(_D.org_id == org_id))).scalar() or 0
        subs = (await db.execute(select(func.count()).select_from(_S).where(_S.org_id == org_id))).scalar() or 0
        if emp or depts or subs:
            raise HTTPException(status_code=409, detail=(
                f"Нельзя удалить организацию: связано сотрудников {int(emp)}, "
                f"отделов {int(depts)}, субсидий {int(subs)}. "
                f"Сначала перенесите/отвяжите их или подтвердите принудительное удаление."
            ))
    await db.delete(org)
    await db.commit()
