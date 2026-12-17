"""Бизнес-логика создания, обновления и регистрации организаций (Правило №5/№6).

Вынесено из `app/routers/organizations.py` для соблюдения порога < 500 строк.
Contractor остаётся единственным источником названия и юр. реквизитов
организации (column_property на `Organization`), за исключением явной отвязки
(`contractor_id=None` в `PUT /api/organizations/{org_id}`).
"""
import uuid
from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import hash_password, OWNER_ROLES
from app.models.contractor import Contractor
from app.models.organization import Organization
from app.models.user import User
from app.models.user_consent import UserConsent
from app.routers.contractors import apply_requisite_fields
from app.routers.legal import client_ip
from app.schemas.schemas import OrganizationCreate, OrganizationOut, RegisterRequest
from app.services.cred_crypto import encrypt_password
from app.services.fio import compose_fio, resolve_user_name_input
from app.services.legal_constants import (
    PD_CONSENT_DOCUMENTS,
    PD_CONSENT_VERSION,
    PORUCHENIE_DOCUMENTS,
    PORUCHENIE_VERSION,
)
from app.services.org_account_resolution import resolve_new_org_root_id
from app.services.org_region_from_address import maybe_set_org_region_from_address
from app.services.org_requisites import org_requisites, resolve_org_display_name
from app.services.password_policy import validate_new_password
from app.utils.email import send_verification_email

# 152-ФЗ: пустая/отсутствующая версия документов делает запись согласия
# юридически бесполезной — через время нельзя доказать, с какой редакцией
# документов согласился пользователь.
CONSENT_VERSION_MISSING_MESSAGE = (
    "Не удалось зафиксировать версию документов, на которые дано согласие — "
    "обновите страницу и повторите"
)

_REQUISITE_FIELDS = (
    'full_name', 'inn', 'kpp', 'ogrn', 'address',
    'signatory_position', 'signatory_last_name', 'signatory_first_name', 'signatory_middle_name',
)


def merge_org_with_contractor(org: Organization, user_count: int = 0) -> OrganizationOut:
    """Return OrganizationOut with legal requisites resolved via org_requisites() (Правило №6)."""
    c = getattr(org, 'contractor', None)
    req = org_requisites(org, c)

    return OrganizationOut(
        id=org.id,
        name=resolve_org_display_name(org, c),
        full_name=req['full_name'],
        inn=req['inn'],
        kpp=req['kpp'],
        ogrn=req['ogrn'],
        address=req['address'],
        signatory=req['signatory'],
        signatory_last_name=req['signatory_last_name'],
        signatory_first_name=req['signatory_first_name'],
        signatory_middle_name=req['signatory_middle_name'],
        is_active=org.is_active,
        created_at=org.created_at,
        user_count=user_count,
        root_org_id=org.root_org_id,
        owner_user_id=org.owner_user_id,
        contractor_id=org.contractor_id,
        org_phone=getattr(c, 'org_phone', None) if c else None,
        org_email=getattr(c, 'org_email', None) if c else None,
        color=org.color,
        postal_address=getattr(c, 'postal_address', None) if c else None,
        okpo=getattr(c, 'okpo', None) if c else None,
        okved=getattr(c, 'okved', None) if c else None,
        bank_name=getattr(c, 'bank_name', None) if c else None,
        treasury_account=getattr(c, 'treasury_account', None) if c else None,
        bik=getattr(c, 'bik', None) if c else None,
        single_treasury_account=getattr(c, 'single_treasury_account', None) if c else None,
        registration_date=str(c.registration_date) if c and getattr(c, 'registration_date', None) else None,
        signatory_position=req['signatory_position'],
        signatory_basis=getattr(c, 'signatory_basis', None) if c else None,
        website=getattr(c, 'website', None) if c else None,
        region=org.region or None,
        contract_city=org.contract_city or None,
        doc_name_exceptions=org.doc_name_exceptions or None,
        has_roseltorg_token=bool(getattr(org, 'roseltorg_token_encrypted', None)),
        has_fabrikant_credentials=bool(
            getattr(org, 'fabrikant_login', None) and getattr(org, 'fabrikant_password_encrypted', None)
        ),
        roseltorg_token_masked="••••••••" if getattr(org, 'roseltorg_token_encrypted', None) else None,
        fabrikant_login=getattr(org, 'fabrikant_login', None) or None,
        fabrikant_password_masked="••••••••" if getattr(org, 'fabrikant_password_encrypted', None) else None,
    )


async def auto_link_contractor_by_inn(
    db: AsyncSession,
    org: Organization,
    data: OrganizationCreate,
) -> None:
    """Если у org.contractor_id пусто — найти контрагента по ИНН из `data`,
    иначе создать минимального контрагента из `data` и привязать."""
    if org.contractor_id:
        return
    inn = (data.inn or '').strip() if data.inn else ''
    contractor = None
    if inn:
        res = await db.execute(select(Contractor).where(Contractor.inn == inn).limit(1))
        contractor = res.scalar_one_or_none()
    if contractor is None:
        contractor = Contractor(
            name=data.name or inn or f"Организация #{org.id}",
            full_name=data.full_name,
            inn=inn or None,
            kpp=data.kpp,
            ogrn=data.ogrn,
            address=data.address,
            signatory=data.signatory,
            org_id=org.id,
        )
        db.add(contractor)
        await db.flush()
    org.contractor_id = contractor.id


async def register_user_and_org(
    data: RegisterRequest,
    request: Request,
    db: AsyncSession,
) -> User:
    """Публичная регистрация: создать org + первого account_owner + согласия 152-ФЗ."""
    if not data.consent_accepted:
        raise HTTPException(
            400,
            "Регистрация невозможна без согласия на обработку персональных данных",
        )
    if not data.consent_version or not data.consent_version.strip():
        raise HTTPException(400, CONSENT_VERSION_MISSING_MESSAGE)
    if not data.poruchenie_accepted:
        raise HTTPException(
            400,
            "Регистрация невозможна без принятия условий поручения обработки "
            "персональных данных сотрудников организации",
        )
    validate_new_password(data.password, identifiers=[data.email, data.username])

    existing_email = (await db.execute(select(User).where(User.email == data.email))).scalar_one_or_none()
    if existing_email:
        raise HTTPException(400, "Пользователь с таким email уже зарегистрирован")
    username = data.username or data.email
    existing_username = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if existing_username:
        username = data.email

    _reg_inn = (data.org_inn or '').strip() or None
    _reg_contractor = None
    if _reg_inn:
        _reg_contractor = (await db.execute(
            select(Contractor).where(Contractor.inn == _reg_inn).limit(1)
        )).scalar_one_or_none()
    if _reg_contractor is None:
        _reg_contractor = Contractor(name=data.org_name or _reg_inn or "Новая организация", inn=_reg_inn)
        db.add(_reg_contractor)
        await db.flush()
    org = Organization(is_active=True, contractor_id=_reg_contractor.id)
    db.add(org)
    await db.flush()
    if _reg_contractor.org_id is None:
        _reg_contractor.org_id = org.id

    token = str(uuid.uuid4())
    _last_name, _first_name, _middle_name, _full_name = resolve_user_name_input(None, None, None, data.full_name)
    user = User(
        username=username,
        password_hash=hash_password(data.password),
        role="account_owner",
        last_name=_last_name,
        first_name=_first_name,
        middle_name=_middle_name,
        full_name=_full_name,
        email=data.email,
        is_email_confirmed=False,
        email_verification_token=token,
        org_id=org.id,
    )
    db.add(user)
    await db.flush()
    org.owner_user_id = user.id

    consent = UserConsent(
        user_id=user.id,
        email=data.email,
        document_version=PD_CONSENT_VERSION,
        documents=list(PD_CONSENT_DOCUMENTS),
        ip_address=client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        source="registration",
    )
    db.add(consent)

    poruchenie_consent = UserConsent(
        user_id=user.id,
        org_id=org.id,
        email=data.email,
        document_version=PORUCHENIE_VERSION,
        documents=list(PORUCHENIE_DOCUMENTS),
        ip_address=client_ip(request),
        user_agent=request.headers.get("User-Agent"),
        source="registration",
    )
    db.add(poruchenie_consent)

    await db.commit()
    await db.refresh(user)
    await send_verification_email(data.email, token)
    return user


async def create_org_record(
    data: OrganizationCreate,
    request: Request,
    db: AsyncSession,
    current_user: User,
) -> OrganizationOut:
    """Создать организацию с привязкой к существующему или новому контрагенту."""
    if current_user.role not in (*OWNER_ROLES,):
        raise HTTPException(403, "Недостаточно прав")
    _becomes_owner = current_user.role == 'account_owner'
    if _becomes_owner and not data.poruchenie_accepted:
        raise HTTPException(
            400,
            "Чтобы добавить организацию, примите условия поручения обработки "
            "персональных данных её сотрудников и контрагентов",
        )
    _inn = (data.inn or '').strip() if data.inn else ''
    if _inn:
        _dup = (await db.execute(
            select(Organization).where(Organization.inn == _inn).limit(1)
        )).scalar_one_or_none()
        if _dup:
            raise HTTPException(400, f"Организация с ИНН {_inn} уже существует: «{_dup.name}» (id={_dup.id}).")

    _org_signatory = data.signatory
    if any([data.signatory_last_name, data.signatory_first_name, data.signatory_middle_name]):
        _org_signatory = compose_fio(
            data.signatory_last_name, data.signatory_first_name, data.signatory_middle_name
        ) or data.signatory

    _explicit_root_org_id = data.root_org_id if current_user.role == 'superadmin' else None
    _root_org_id = await resolve_new_org_root_id(db, current_user.org_id, _explicit_root_org_id)

    org = Organization(
        is_active=True,
        root_org_id=_root_org_id,
        owner_user_id=current_user.id if _becomes_owner else None,
        contractor_id=data.contractor_id,
        color=data.color,
        doc_name_exceptions=data.doc_name_exceptions or None,
    )
    if data.roseltorg_token and data.roseltorg_token.strip():
        org.roseltorg_token_encrypted = encrypt_password(data.roseltorg_token.strip())
    if data.fabrikant_login:
        org.fabrikant_login = data.fabrikant_login.strip() or None
    if data.fabrikant_password and data.fabrikant_password.strip():
        org.fabrikant_password_encrypted = encrypt_password(data.fabrikant_password.strip())
    maybe_set_org_region_from_address(org, data.address)
    db.add(org)
    await db.flush()
    await auto_link_contractor_by_inn(db, org, data)

    _linked_contractor = (await db.execute(
        select(Contractor).where(Contractor.id == org.contractor_id)
    )).scalar_one_or_none()
    if _linked_contractor is not None:
        _new_fields = {
            'name': data.name,
            'full_name': data.full_name,
            'inn': data.inn,
            'kpp': data.kpp,
            'ogrn': data.ogrn,
            'address': data.address,
            'signatory_position': data.signatory_position,
            'signatory_last_name': data.signatory_last_name,
            'signatory_first_name': data.signatory_first_name,
            'signatory_middle_name': data.signatory_middle_name,
        }
        _updates = {f: v for f, v in _new_fields.items() if v is not None and not getattr(_linked_contractor, f, None)}
        if _updates:
            apply_requisite_fields(_linked_contractor, _updates)
        if _org_signatory and not _linked_contractor.signatory:
            _linked_contractor.signatory = _org_signatory

    if _becomes_owner:
        db.add(UserConsent(
            user_id=current_user.id,
            org_id=org.id,
            email=current_user.email or "",
            document_version=PORUCHENIE_VERSION,
            documents=list(PORUCHENIE_DOCUMENTS),
            ip_address=client_ip(request),
            user_agent=request.headers.get("User-Agent"),
            source="org_create",
        ))
    await db.commit()
    org.contractor = _linked_contractor
    return merge_org_with_contractor(org, user_count=0)


def _apply_etp_keys(org: Organization, data: OrganizationCreate) -> None:
    """Обновить зашифрованные ключи площадок (ЭТП) на организации."""
    if data.roseltorg_token is not None:
        t = data.roseltorg_token.strip()
        if t and not t.startswith("•••"):
            org.roseltorg_token_encrypted = encrypt_password(t)
        elif t == "":
            org.roseltorg_token_encrypted = None
    if data.fabrikant_login is not None:
        org.fabrikant_login = data.fabrikant_login.strip() or None
    if data.fabrikant_password is not None:
        p = data.fabrikant_password.strip()
        if p and not p.startswith("•••"):
            org.fabrikant_password_encrypted = encrypt_password(p)
        elif p == "":
            org.fabrikant_password_encrypted = None


def _sync_contractor_fields(
    contractor: Contractor,
    data: OrganizationCreate,
    only_empty: bool,
) -> None:
    """Синхронизировать название и реквизиты организации в привязанный Contractor."""
    if data.name is not None:
        if only_empty:
            if not contractor.name:
                contractor.name = data.name
        elif data.name != contractor.name:
            contractor.name = data.name

    _updates = {}
    for f in _REQUISITE_FIELDS:
        val = getattr(data, f, None)
        if val is None:
            continue
        if only_empty and getattr(contractor, f, None):
            continue
        _updates[f] = val or None
    if _updates:
        apply_requisite_fields(contractor, _updates)

    if data.signatory is not None and not any(
        getattr(data, f, None) for f in ('signatory_last_name', 'signatory_first_name', 'signatory_middle_name')
    ):
        if not only_empty or not contractor.signatory:
            contractor.signatory = data.signatory or None


async def update_org_record(
    org_id: int,
    data: OrganizationCreate,
    db: AsyncSession,
    org_loader=None,
) -> OrganizationOut:
    """Обновить организацию, включая явную отвязку (`contractor_id=None`) и перепривязку."""
    org = org_loader
    if org is None:
        from sqlalchemy.orm import selectinload
        res = await db.execute(
            select(Organization)
            .options(selectinload(Organization.contractor))
            .where(Organization.id == org_id)
        )
        org = res.scalar_one_or_none()
    if not org:
        raise HTTPException(404, "Организация не найдена")

    prev_contractor_id = org.contractor_id
    contractor_id_set = "contractor_id" in data.model_fields_set
    _inn = (data.inn or '').strip() if data.inn else ''
    explicit_unlink = (
        contractor_id_set
        and data.contractor_id is None
        and (prev_contractor_id is not None or not _inn)
    )
    explicit_rebind = (
        contractor_id_set
        and data.contractor_id is not None
        and data.contractor_id != prev_contractor_id
    )

    # При смене ИНН у текущего контрагента проверяем уникальность между организациями;
    # при явной отвязке или перепривязке на существующего контрагента проверку не блокируем.
    if not explicit_unlink and not explicit_rebind and _inn and _inn != (org.inn or ''):
        _dup = (await db.execute(
            select(Organization).where(Organization.inn == _inn, Organization.id != org_id).limit(1)
        )).scalar_one_or_none()
        if _dup:
            raise HTTPException(400, f"Организация с ИНН {_inn} уже существует: «{_dup.name}» (id={_dup.id}).")

    if data.color is not None:
        org.color = data.color or None
    if data.doc_name_exceptions is not None:
        org.doc_name_exceptions = data.doc_name_exceptions or None

    contractor: Optional[Contractor] = None
    if explicit_unlink:
        org.contractor_id = None
        org.contractor = None
    elif data.contractor_id is not None:
        if org.contractor is not None and org.contractor.id == data.contractor_id:
            contractor = org.contractor
        else:
            contractor = (await db.execute(
                select(Contractor).where(Contractor.id == data.contractor_id)
            )).scalar_one_or_none()
        if contractor is None:
            raise HTTPException(404, "Контрагент не найден")
        org.contractor_id = data.contractor_id

    _apply_etp_keys(org, data)

    if not explicit_unlink and contractor is None:
        if org.contractor_id:
            if org.contractor is not None and org.contractor.id == org.contractor_id:
                contractor = org.contractor
            else:
                contractor = (await db.execute(
                    select(Contractor).where(Contractor.id == org.contractor_id)
                )).scalar_one_or_none()
        else:
            await auto_link_contractor_by_inn(db, org, data)
            if org.contractor_id:
                contractor = (await db.execute(
                    select(Contractor).where(Contractor.id == org.contractor_id)
                )).scalar_one_or_none()

    if not explicit_unlink and contractor is None:
        raise HTTPException(
            500,
            "Не удалось определить контрагента организации — реквизиты не сохранены",
        )

    if contractor is not None:
        _sync_contractor_fields(contractor, data, only_empty=explicit_rebind)

    maybe_set_org_region_from_address(org, data.address or (contractor.address if contractor else None))
    await db.commit()
    org.contractor = contractor
    count_q = await db.execute(select(func.count()).where(User.org_id == org.id))
    return merge_org_with_contractor(org, user_count=count_q.scalar() or 0)
