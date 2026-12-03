"""Тонкий роутер плашки «Запланировано, но работа не начата» (Правило №5).

GET /api/subsidies/{subsidy_id}/not-started
"""
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user
from app.database import get_db
from app.models.user import User
from app.services.subsidy_not_started import get_subsidy_not_started

router = APIRouter(prefix="/api/subsidies", tags=["subsidies"])


@router.get("/{subsidy_id}/not-started")
async def get_not_started(
    subsidy_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await get_subsidy_not_started(db, current_user, subsidy_id)
