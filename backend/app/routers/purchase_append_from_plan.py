"""Прямой перенос плановых позиций ФЭО в существующую закупку — тонкий роутер
(Правило №5): парсит запрос и делегирует в
app/services/purchase_append_from_plan.py.

POST /api/purchases/{purchase_id}/append-from-plan
"""
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import get_current_user
from app.database import get_db
from app.services.plan_to_wish import PlanToWishItemInput
from app.services.purchase_append_from_plan import append_items_from_plan_to_purchase

router = APIRouter(prefix="/api/purchases", tags=["purchases"])


class PurchaseAppendItemIn(BaseModel):
    feo_planned_item_id: int
    quantity: Decimal = Field(gt=0)
    product_id: Optional[int] = None
    item_name: Optional[str] = None
    unit_price: Optional[Decimal] = None
    price_source: Optional[str] = None


class PurchaseAppendRequest(BaseModel):
    subsidy_id: Optional[int] = None
    items: List[PurchaseAppendItemIn]


@router.post("/{purchase_id}/append-from-plan")
async def post_append_items_from_plan_to_purchase(
    purchase_id: int,
    body: PurchaseAppendRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    items = [
        PlanToWishItemInput(
            feo_planned_item_id=it.feo_planned_item_id,
            quantity=it.quantity,
            product_id=it.product_id,
            item_name=it.item_name,
            unit_price=it.unit_price,
            price_source=it.price_source,
        )
        for it in body.items
    ]
    return await append_items_from_plan_to_purchase(
        db=db,
        current_user=current_user,
        purchase_id=purchase_id,
        items=items,
        subsidy_id=body.subsidy_id,
    )
