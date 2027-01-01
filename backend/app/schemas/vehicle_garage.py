"""Pydantic v2 схемы для 3D-гаража автомобиля (/api/vehicles/{id}/garage)."""
from __future__ import annotations

from datetime import date, datetime
import re
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

PaintFinish = Literal["gloss", "metallic", "matte"]


class Vehicle3DModelOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: str
    label: str
    category: str
    url: str


class GarageModelUpdate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_3d_id: Optional[str] = None


class GarageModelOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_3d_id: str
    model_3d_url: str
    model_3d_label: str
    model_3d_category: str
    model_3d_is_override: bool = False


class GaragePaintUpdate(BaseModel):
    paint_color: Optional[str] = None
    paint_finish: PaintFinish = "gloss"

    @field_validator("paint_color")
    @classmethod
    def validate_hex_color(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if not re.match(r"^#[0-9A-Fa-f]{6}$", cleaned):
            raise ValueError("Цвет кузова должен быть в формате #RRGGBB")
        return cleaned.upper()


class GaragePaintOut(BaseModel):
    paint_color: Optional[str] = None
    paint_finish: str = "gloss"


class VehicleGarageSummaryOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: int
    brand: Optional[str] = None
    model: Optional[str] = None
    plate: Optional[str] = None
    vin: Optional[str] = None
    year_of_manufacture: Optional[int] = None
    color: Optional[str] = None
    type: Optional[str] = None
    body_type: Optional[str] = None
    state: Optional[str] = None
    current_odometer_km: Optional[int] = None
    next_to_km: Optional[int] = None
    last_to_mileage_km: Optional[int] = None
    last_to_date: Optional[date] = None
    tech_inspection_until: Optional[date] = None
    engine_power_hp: Optional[int] = None
    engine_volume_l: Optional[float] = None
    fuel_type: Optional[str] = None
    owner_org_name: Optional[str] = None
    assigned_org_name: Optional[str] = None
    model_image_url: Optional[str] = None
    model_3d_id: str
    model_3d_url: str
    model_3d_label: str
    model_3d_category: str
    model_3d_is_override: bool = False
    paint_color: Optional[str] = None
    paint_finish: str = "gloss"
    custom_scan_id: Optional[int] = None
    custom_scan_title: Optional[str] = None


class GarageRepairAttachmentOut(BaseModel):
    id: int
    kind: str
    filename: str
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    created_at: Optional[datetime] = None
    download_url: str


class GarageRepairOut(BaseModel):
    id: int
    vehicle_id: int
    date: date
    description: Optional[str] = None
    cost_amount: Optional[float] = None
    performed_by_name: Optional[str] = None
    mileage_at_repair: Optional[int] = None
    status: str
    purchase_id: Optional[int] = None
    attachments_count: int = 0
    attachments: List[GarageRepairAttachmentOut] = []
    created_at: datetime


class GaragePartOut(BaseModel):
    item_id: int
    purchase_id: int
    purchase_number: Optional[str] = None
    purchase_date: Optional[date] = None
    purchase_status: Optional[str] = None
    purchase_subject: Optional[str] = None
    repair_id: Optional[int] = None
    product_id: Optional[int] = None
    item_vehicle_id: Optional[int] = None
    item_name: str
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    total_price: Optional[float] = None
    product_photo_url: Optional[str] = None
    category: Optional[str] = None


class GarageDefectCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    comment: Optional[str] = None
    zone: Optional[str] = Field(default=None, max_length=120)
    severity: str = "medium"
    status: str = "open"
    pos_x: float
    pos_y: float
    pos_z: float
    normal_x: Optional[float] = None
    normal_y: Optional[float] = None
    normal_z: Optional[float] = None
    linked_repair_id: Optional[int] = None
    linked_purchase_item_id: Optional[int] = None


class GarageDefectPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    comment: Optional[str] = None
    zone: Optional[str] = Field(default=None, max_length=120)
    severity: Optional[str] = None
    status: Optional[str] = None
    pos_x: Optional[float] = None
    pos_y: Optional[float] = None
    pos_z: Optional[float] = None
    normal_x: Optional[float] = None
    normal_y: Optional[float] = None
    normal_z: Optional[float] = None
    linked_repair_id: Optional[int] = None
    linked_purchase_item_id: Optional[int] = None


class GarageDefectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    title: str
    comment: Optional[str] = None
    zone: Optional[str] = None
    severity: str
    status: str
    pos_x: float
    pos_y: float
    pos_z: float
    normal_x: Optional[float] = None
    normal_y: Optional[float] = None
    normal_z: Optional[float] = None
    linked_repair_id: Optional[int] = None
    linked_purchase_item_id: Optional[int] = None
    created_by_id: Optional[int] = None
    created_by_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class GarageSummaryMetricsOut(BaseModel):
    repairs_count: int = 0
    repairs_total_cost: float = 0.0
    parts_count: int = 0
    parts_total_cost: float = 0.0
    defects_open_count: int = 0
    defects_total_count: int = 0
    km_to_next_to: Optional[int] = None


class VehicleGarageOut(BaseModel):
    vehicle: VehicleGarageSummaryOut
    catalog_3d: List[Vehicle3DModelOut]
    repairs: List[GarageRepairOut]
    parts: List[GaragePartOut]
    defects: List[GarageDefectOut]
    summary: GarageSummaryMetricsOut
    custom_scan_id: Optional[int] = None
    custom_scan_title: Optional[str] = None


class GarageApplyScanIn(BaseModel):
    scan_id: Optional[int] = None


class GarageApplyScanOut(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    ok: bool = True
    custom_scan_id: Optional[int] = None
    custom_scan_title: Optional[str] = None
    model_3d_url: str


class GarageLinkablePurchaseOut(BaseModel):
    id: int
    purchase_number: Optional[str] = None
    subject: Optional[str] = None
    purchase_date: Optional[date] = None
    status: Optional[str] = None
    total_amount: Optional[float] = None
    items_count: int = 0
    vehicle_id: Optional[int] = None
    vehicle_plate: Optional[str] = None


class GarageLinkPurchaseIn(BaseModel):
    purchase_id: int
    repair_id: Optional[int] = None
    create_repair: bool = False
    repair_date: Optional[date] = None
    repair_description: Optional[str] = None
    mileage_at_repair: Optional[int] = None
    performed_by_name: Optional[str] = None


class GarageLinkPurchaseOut(BaseModel):
    ok: bool = True
    purchase_id: int
    repair_id: Optional[int] = None
