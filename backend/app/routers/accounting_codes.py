"""Роутер бухгалтерских кодов позиций (ОКПД2, КОСГУ, Счёт дебета), автоподбора и выгрузки АО-1 (.docx / .xlsx)."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
import re
from types import SimpleNamespace
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.jwt import ADMIN_ROLES, get_current_user
from app.auth.object_visibility import ensure_purchase_visible
from app.auth.permissions import can_manage_purchase
from app.database import get_db
from app.models.contractor import Contractor
from app.models.event import Event
from app.models.feo_category import FeoCategory
from app.models.organization import Organization
from app.models.purchase import Purchase
from app.models.purchase_item import PurchaseItem
from app.models.purchase_receipt import PurchaseReceipt
from app.models.subsidy import Subsidy
from app.models.user import User
from app.models.user_organization import UserOrganization
from app.routers.purchases import _has_purchase_write_access
from app.services.accounting_codes_catalog import (
    DEBIT_ACCOUNTS_CATALOG,
    KOSGU_CATALOG,
    normalize_code_str,
    normalize_debit_account,
)
from app.services.advance_accounting_codes import auto_fill_purchase_accounting_codes
from app.services.documents.advance_events_context import load_advance_event_and_contractor_maps
from app.services.documents.advance_report_ao1_docx import build_advance_report_ao1_docx
from app.services.documents.advance_report_ao1_xlsx import build_advance_report_ao1_xlsx
from app.services.documents.contexts import _resolve_user_dept, _resolve_user_position
from app.services.documents.contexts_org_people import CHIEF_ACCOUNTANT_POSITION
from app.services.fio import compose_fio
from app.services.org_requisites import resolve_org_display_name
from app.services.user_position import resolve_user_position

catalog_router = APIRouter(prefix="/api/accounting-codes", tags=["accounting-codes"])
purchase_router = APIRouter(prefix="/api/purchases", tags=["accounting-codes"])

_FINALIZED_STATUSES = {"paid", "completed", "delivered", "ordered", "contracted"}


class AccountingCodesPatchBody(BaseModel):
    okpd2_code: Optional[str] = None
    kosgu_code: Optional[str] = None
    debit_account: Optional[str] = None


class AutoFillAccountingCodesBody(BaseModel):
    force: bool = False


async def _is_accountant_or_admin(user: User, db: AsyncSession) -> bool:
    role = getattr(user, "role", None)
    if role in ADMIN_ROLES or role == "accountant":
        return True
    pos_direct = (getattr(user, "position", None) or "").lower()
    if "бухгалтер" in pos_direct:
        return True
    try:
        rows = (
            await db.execute(select(UserOrganization).where(UserOrganization.user_id == user.id))
        ).scalars().all()
        pos = resolve_user_position(user, org_id=getattr(user, "org_id", None), memberships=rows) or ""
        return "бухгалтер" in pos.lower()
    except Exception:
        return False


@catalog_router.get("/catalog")
async def get_accounting_codes_catalog(_user: User = Depends(get_current_user)):
    """Возвращает справочники КОСГУ (Приказ №209н) и рабочего плана счетов (Приказ №94н)."""
    return {
        "kosgu": KOSGU_CATALOG,
        "debit_accounts": DEBIT_ACCOUNTS_CATALOG,
    }


@purchase_router.patch("/{purchase_id}/items/{item_id}/accounting-codes")
async def patch_item_accounting_codes(
    purchase_id: int,
    item_id: int,
    body: AccountingCodesPatchBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Правка ОКПД2/КОСГУ/Счёта дебета позиции (бухгалтеру/админу доступно в любом статусе)."""
    p = await db.get(Purchase, purchase_id)
    if not p:
        raise HTTPException(404, "Закупка не найдена")
    it = await db.get(PurchaseItem, item_id)
    if not it or it.purchase_id != purchase_id:
        raise HTTPException(404, "Позиция не найдена")

    is_priv = await _is_accountant_or_admin(current_user, db)
    if not is_priv:
        can_write = await can_manage_purchase(current_user, p, db) or await _has_purchase_write_access(current_user, db)
        if not can_write:
            raise HTTPException(403, "Нет прав на редактирование кодов")
        if getattr(p, "approval_status", None) == "approved" or getattr(p, "status", None) in _FINALIZED_STATUSES:
            raise HTTPException(
                403,
                "Редактирование бухгалтерских кодов после утверждения доступно только бухгалтеру или администратору",
            )

    fields_set = body.model_fields_set
    if "okpd2_code" in fields_set:
        val = normalize_code_str(body.okpd2_code)
        it.okpd2_code = val[:32] if val else None
    if "kosgu_code" in fields_set:
        val = normalize_code_str(body.kosgu_code)
        it.kosgu_code = val[:16] if val else None
    if "debit_account" in fields_set:
        it.debit_account = normalize_debit_account(body.debit_account)

    it.codes_locked_by_user = True
    await db.commit()
    return {
        "id": it.id,
        "okpd2_code": it.okpd2_code,
        "kosgu_code": it.kosgu_code,
        "debit_account": it.debit_account,
        "codes_locked_by_user": True,
    }


@purchase_router.post("/{purchase_id}/auto-fill-accounting-codes")
async def auto_fill_accounting_codes_endpoint(
    purchase_id: int,
    body: AutoFillAccountingCodesBody = Body(default_factory=AutoFillAccountingCodesBody),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Автоподбор ОКПД2, КОСГУ и счёта дебета для позиций авансового отчёта."""
    res = await db.execute(
        select(Purchase)
        .options(selectinload(Purchase.items))
        .where(Purchase.id == purchase_id)
    )
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(404, "Закупка не найдена")

    if not await _is_accountant_or_admin(current_user, db):
        can_write = await can_manage_purchase(current_user, p, db) or await _has_purchase_write_access(current_user, db)
        if not can_write:
            raise HTTPException(403, "Нет прав на автоподбор кодов")

    result = await auto_fill_purchase_accounting_codes(db, p, force=body.force)
    await db.commit()
    return result


async def _load_ao1_metadata(
    db: AsyncSession,
    p: Purchase,
    *,
    employee_user_id: Optional[int] = None,
) -> dict:
    """Собирает реквизиты организации, подотчётного лица, главбуха и справочников для АО-1."""
    sub_row = (
        (await db.execute(select(Subsidy.org_id, Subsidy.name).where(Subsidy.id == p.subsidy_id))).one_or_none()
        if getattr(p, "subsidy_id", None)
        else None
    )
    org_id = sub_row[0] if sub_row else None
    subsidy_name = (sub_row[1] or "").strip() if sub_row and sub_row[1] else None
    org_row = None
    if org_id:
        org_row = (
            await db.execute(
                select(
                    Organization.id,
                    Organization.contractor_id,
                    Organization.director_position,
                    Organization.director_last_name,
                    Organization.director_first_name,
                    Organization.director_middle_name,
                    Organization.doc_name_exceptions,
                ).where(Organization.id == org_id)
            )
        ).one_or_none()
    customer_ctr = (
        (await db.execute(select(Contractor).where(Contractor.id == org_row.contractor_id))).scalar_one_or_none()
        if org_row and org_row.contractor_id
        else None
    )

    org_name = ""
    if customer_ctr and (customer_ctr.full_name or customer_ctr.name):
        org_name = (customer_ctr.full_name or customer_ctr.name or "").strip()
    elif org_row:
        org_stub = SimpleNamespace(doc_name_exceptions=org_row.doc_name_exceptions)
        org_name = resolve_org_display_name(org_stub, customer_ctr) or ""
    org_okpo = (getattr(customer_ctr, "okpo", None) or "").strip() if customer_ctr else ""

    director_pos = ""
    director_fio = ""
    if org_row:
        director_pos = (org_row.director_position or "").strip()
        director_fio = compose_fio(
            org_row.director_last_name,
            org_row.director_first_name,
            org_row.director_middle_name,
        ) or ""
    if not director_fio and customer_ctr:
        director_pos = director_pos or (customer_ctr.signatory_position or "").strip()
        director_fio = (customer_ctr.signatory or "").strip()

    chief_accountant_fio = ""
    if org_id:
        uo_raw = (
            await db.execute(
                select(
                    UserOrganization.id,
                    UserOrganization.user_id,
                    UserOrganization.org_id,
                    UserOrganization.position,
                )
                .where(UserOrganization.org_id == org_id)
                .order_by(UserOrganization.user_id, UserOrganization.id)
            )
        ).all()
        uo_rows = [
            SimpleNamespace(id=r.id, user_id=r.user_id, org_id=r.org_id, position=r.position)
            for r in uo_raw
        ]
        user_ids = sorted({r.user_id for r in uo_rows})
        if user_ids:
            users_map = {
                u.id: u
                for u in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
            }
            for uid in user_ids:
                u = users_map.get(uid)
                if not u:
                    continue
                pos = resolve_user_position(u, org_id=org_id, memberships=[m for m in uo_rows if m.user_id == uid])
                if pos and pos.strip().lower() == CHIEF_ACCOUNTANT_POSITION:
                    chief_accountant_fio = (u.full_name or "").strip()
                    break

    acc_user = None
    if employee_user_id is not None:
        acc_user = (await db.execute(select(User).where(User.id == employee_user_id))).scalar_one_or_none()
    if acc_user is None:
        acc_user_id = (
            getattr(p, "reimbursement_user_id", None)
            or getattr(p, "assigned_user_id", None)
            or getattr(p, "responsible_user_id", None)
            or getattr(p, "created_by", None)
        )
        if acc_user_id:
            acc_user = (await db.execute(select(User).where(User.id == acc_user_id))).scalar_one_or_none()
    accountable_fio = (acc_user.full_name or acc_user.username or "").strip() if acc_user else ""
    accountable_position = await _resolve_user_position(acc_user, db, org_id) if acc_user else ""
    dept_name = await _resolve_user_dept(acc_user, db, org_id) if acc_user else ""
    raw_tab = getattr(acc_user, "tab_number", None) if acc_user else None
    if not isinstance(raw_tab, str) or not raw_tab.strip():
        raw_tab = getattr(acc_user, "driver_tab_number", None) if acc_user else None
    accountable_tab_number = raw_tab.strip() if isinstance(raw_tab, str) else ""

    items = list(getattr(p, "items", None) or [])
    event_names, contractor_names = await load_advance_event_and_contractor_maps(p, db)
    c_ids = {getattr(it, "contractor_id", None) for it in items if getattr(it, "contractor_id", None)}
    contractor_inns: dict[int, str] = {}
    if c_ids:
        for cid, cinn in (await db.execute(select(Contractor.id, Contractor.inn).where(Contractor.id.in_(c_ids)))).all():
            if cinn:
                contractor_inns[cid] = cinn

    feo_ids = {getattr(it, "feo_category_id", None) for it in items if getattr(it, "feo_category_id", None)}
    if getattr(p, "feo_category_id", None):
        feo_ids.add(p.feo_category_id)
    feo_names: dict[int, str] = {}
    if feo_ids:
        for fid, fname in (await db.execute(select(FeoCategory.id, FeoCategory.name).where(FeoCategory.id.in_(feo_ids)))).all():
            if fname:
                feo_names[fid] = fname

    return {
        "org_name": org_name,
        "org_okpo": org_okpo,
        "dept_name": dept_name,
        "director_pos": director_pos,
        "director_fio": director_fio,
        "chief_accountant_fio": chief_accountant_fio,
        "accountable_fio": accountable_fio,
        "accountable_position": accountable_position,
        "accountable_tab_number": accountable_tab_number,
        "event_names": event_names,
        "contractor_names": contractor_names,
        "contractor_inns": contractor_inns,
        "feo_names": feo_names,
        "subsidy_name": subsidy_name,
    }


async def _load_ao1_export_context(
    db: AsyncSession,
    current_user: User,
    purchase_id: int,
    *,
    employee_user_id: Optional[int] = None,
) -> tuple[Purchase, list[PurchaseReceipt], dict]:
    """Проверяет доступ и загружает закупку, чеки и метаданные для выгрузки АО-1."""
    await ensure_purchase_visible(current_user, purchase_id, db)

    res = await db.execute(
        select(Purchase)
        .execution_options(populate_existing=True)
        .options(
            selectinload(Purchase.items).selectinload(PurchaseItem.product),
            selectinload(Purchase.items).selectinload(PurchaseItem.contractor),
            selectinload(Purchase.items).selectinload(PurchaseItem.event),
            selectinload(Purchase.items).selectinload(PurchaseItem.feo_category),
            selectinload(Purchase.event),
        )
        .where(Purchase.id == purchase_id)
    )
    p = res.scalar_one_or_none()
    if not p:
        raise HTTPException(404, "Закупка не найдена")

    receipts = list(
        (
            await db.execute(
                select(PurchaseReceipt)
                .where(PurchaseReceipt.purchase_id == purchase_id)
                .order_by(PurchaseReceipt.receipt_datetime.asc(), PurchaseReceipt.id.asc())
            )
        ).scalars().all()
    )
    meta = (
        await _load_ao1_metadata(db, p, employee_user_id=employee_user_id)
        if employee_user_id is not None
        else await _load_ao1_metadata(db, p)
    )
    return p, receipts, meta


def _ao1_content_disposition(p: Purchase, ext: str, *, meta: Optional[dict] = None) -> dict[str, str]:
    from app.services.advance_title import (
        format_advance_filename_part,
        resolve_purchase_advance_amount,
    )

    num_label = getattr(p, "registry_number", None) or getattr(p, "purchase_number", None) or p.id
    date_tag = datetime.now().strftime("%Y%m%d")
    sub_name = (
        (meta or {}).get("subsidy_name")
        or getattr(getattr(p, "subsidy", None), "name", None)
        or getattr(p, "subsidy_name", None)
    )
    ru = getattr(p, "reimbursement_user", None)
    rec_name = (
        (meta or {}).get("accountable_fio")
        or (getattr(ru, "full_name", None) or getattr(ru, "username", None) if ru is not None else None)
        or getattr(p, "reimbursement_user_name", None)
    )
    adv_part = format_advance_filename_part(
        sub_name,
        rec_name,
        resolve_purchase_advance_amount(p),
        getattr(p, "subject", None),
        number=num_label,
        max_len=110,
    )
    if adv_part:
        filename = f"АО-1_{adv_part}_{date_tag}.{ext}"
    else:
        filename = f"АО-1_отчет_{num_label}_{date_tag}.{ext}"
    ascii_num = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(num_label)).strip("_") or str(p.id)
    ascii_filename = f"AO-1_{ascii_num}_{date_tag}.{ext}"
    return {
        "Content-Disposition": (
            f'attachment; filename="{ascii_filename}"; '
            f"filename*=UTF-8''{quote(filename, safe='-_.~')}"
        ),
    }


@purchase_router.get("/{purchase_id}/advance-report-ao1.docx")
async def export_advance_report_ao1_docx(
    purchase_id: int,
    employee_user_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Выгрузка оригинального печатного бланка АО-1 (ОКУД 0302001) в формате Word (.docx)."""
    p, receipts, meta = await _load_ao1_export_context(
        db, current_user, purchase_id, employee_user_id=employee_user_id
    )
    docx_bytes = build_advance_report_ao1_docx(p, receipts=receipts, **meta)
    return StreamingResponse(
        BytesIO(docx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers=_ao1_content_disposition(p, "docx", meta=meta),
    )


@purchase_router.get("/{purchase_id}/advance-report-ao1.xlsx")
async def export_advance_report_ao1_xlsx(
    purchase_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Выгрузка чистого 1-листового Excel «Позиции (для 1С)» по авансовому отчёту."""
    p, receipts, meta = await _load_ao1_export_context(db, current_user, purchase_id)
    buf = build_advance_report_ao1_xlsx(p, receipts=receipts, **meta)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_ao1_content_disposition(p, "xlsx", meta=meta),
    )
