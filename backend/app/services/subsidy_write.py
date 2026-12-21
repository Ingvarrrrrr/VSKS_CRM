"""Запись правки субсидии (PUT /api/subsidies/{id}) — вынесено из
app/routers/subsidies.py::update_subsidy (волна «Корректировка утверждённой
субсидии через проверку», 02.10.2026, план breezy-mixing-lovelace.md), по той
же причине, что и app/services/feo_item_write.py (см. его докстринг):
применение накопленных правок корректировки позже обязано пройти ТУ ЖЕ
проверку дубля имени и ТУ ЖЕ запись BudgetHistory, что и прямая правка.

НЕ проверяет права доступа (subsidy.edit / черновик-автор — остаётся в
роутере) и НЕ коммитит транзакцию. Роутер вокруг этой функции сохраняет
СВОЙ ALTER-fallback (db_subsidy пересоздаётся после rollback при
ProgrammingError/IntegrityError, см. его докстринг) — повторный вызов этой же
функции на свежезагруженном db_subsidy даёт тот же результат, что и повтор
setattr-цикла в оригинале (old_budget пересчитывается внутри функции заново из
db_subsidy.budget ДО setattr — после отката первой попытки это то же исходное
значение, что и раньше, расхождения нет).
"""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import OWNER_ROLES
from app.models.contractor import Contractor
from app.models.subsidy import Subsidy
from app.services.org_dedup import _materialize_org_from_contractor


def validate_ceiling_block_mode_change(
    user,
    requested_mode: Optional[str],
    current_mode: Optional[str] = "culprits_only",
) -> None:
    """Только хозяин аккаунта / суперадмин (OWNER_ROLES) может менять ceiling_block_mode.
    Значение None или совпадающее с текущим (или с дефолтным 'culprits_only' при создании)
    разрешено всем ролям с правом редактирования/создания субсидии."""
    if requested_mode is None:
        return
    effective_current = current_mode or "culprits_only"
    if requested_mode != effective_current and getattr(user, "role", None) not in OWNER_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Изменять режим блокировки при превышении ФЭО может только хозяин аккаунта",
        )


async def apply_subsidy_update(
    db: AsyncSession,
    user,
    db_subsidy: Subsidy,
    payload: dict,
    *,
    reason: Optional[str] = None,
) -> None:
    """Дубль-проверка имени + setattr по payload + запись BudgetHistory при
    изменении budget. Мутирует db_subsidy на месте, ничего не возвращает."""
    if "ceiling_block_mode" in payload:
        req_mode = payload.get("ceiling_block_mode")
        validate_ceiling_block_mode_change(user, req_mode, db_subsidy.ceiling_block_mode)
        if req_mode is None:
            payload = {k: v for k, v in payload.items() if k != "ceiling_block_mode"}

    _upd_name = (payload.get('name') or '').strip()
    if _upd_name:
        _dup = (await db.execute(
            select(Subsidy.id).where(
                func.lower(func.trim(Subsidy.name)) == _upd_name.lower(),
                Subsidy.id != db_subsidy.id,
            )
        )).first()
        if _dup:
            raise HTTPException(status_code=409, detail=f"Субсидия с названием «{_upd_name}» уже существует")

    old_budget = db_subsidy.budget  # capture BEFORE setattr loop

    import json
    for key, value in payload.items():
        if key == 'commission_members' and isinstance(value, (list, dict)):
            value = json.dumps(value, ensure_ascii=False)
        setattr(db_subsidy, key, value)
    # calculated_budget — deprecated колонка (Правило №6), НЕ пишется — см.
    # app.services.subsidy_budget, считается на чтении.

    if "contractor_id" in payload and db_subsidy.contractor_id is not None:
        contractor = await db.get(Contractor, db_subsidy.contractor_id)
        if contractor is not None:
            _grantee_org = await _materialize_org_from_contractor(
                db, contractor, getattr(user, "org_id", None), commit=False
            )
            if _grantee_org is not None and _grantee_org.id:
                db_subsidy.org_id = _grantee_org.id

    if old_budget != db_subsidy.budget:
        from app.models.budget_history import BudgetHistory as _BH
        db.add(_BH(
            subsidy_id=db_subsidy.id,
            purchase_id=None,
            entity_type="subsidy",
            old_value=float(old_budget) if old_budget is not None else None,
            new_value=float(db_subsidy.budget) if db_subsidy.budget is not None else None,
            changed_by_id=user.id,
            changed_by_name=getattr(user, 'full_name', None) or user.username,
            reason=reason,
        ))
