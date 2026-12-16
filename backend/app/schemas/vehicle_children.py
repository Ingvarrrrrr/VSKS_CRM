"""
Child Pydantic v2 schemas for Vehicle Fleet module (split from vehicle.py, Правило №5).

Schemas:
  VehicleAttachmentOut
  FieldHistoryOut
  RepairAttachmentOut / RepairCreate / RepairPatch / RepairOut
  OdometerCreate / OdometerOut
  FuelLogCreate / FuelLogOut
  ExternalDriverCreate / ExternalDriverPatch / ExternalDriverOut
  TripCreate / TripPatch / TripOut
  VehiclePassOut / VehiclePassCreate / VehiclePassPatch / VehiclePassCopyRequest
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, model_validator


# ─────────────────────── VehicleAttachment ───────────────────────

class VehicleAttachmentOut(BaseModel):
    """Метаданные документа/фото ТС без file_data (bytea не отдаём в списках)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    kind: str
    name: str
    mime: Optional[str] = None
    size: Optional[int] = None
    sha256: Optional[str] = None
    uploaded_at: datetime
    uploaded_by_id: Optional[int] = None
    policy_number: Optional[str] = None
    issued_at: Optional[date] = None
    expires_at: Optional[date] = None


# ─────────────────────── FieldHistory ───────────────────────

class FieldHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    field_key: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    changed_at: datetime
    changed_by_user_id: Optional[int] = None
    changed_by_name: Optional[str] = None
    comment: Optional[str] = None


# ─────────────────────── RepairAttachment ───────────────────────

class RepairAttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    repair_id: int
    kind: str
    name: str
    mime: Optional[str] = None
    size: Optional[int] = None
    sha256: Optional[str] = None
    uploaded_at: datetime
    uploaded_by_id: Optional[int] = None


# ─────────────────────── VehicleRepair ───────────────────────

class RepairCreate(BaseModel):
    vehicle_id: int
    date: date
    description: Optional[str] = None
    cost_amount: Optional[Decimal] = None
    performed_by_name: Optional[str] = None
    mileage_at_repair: Optional[int] = None
    status: str = "planned"
    purchase_id: Optional[int] = None


class RepairPatch(BaseModel):
    date: Optional[date] = None
    description: Optional[str] = None
    cost_amount: Optional[Decimal] = None
    performed_by_name: Optional[str] = None
    mileage_at_repair: Optional[int] = None
    status: Optional[str] = None
    purchase_id: Optional[int] = None


class RepairOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    date: date
    description: Optional[str] = None
    cost_amount: Optional[Decimal] = None
    performed_by_name: Optional[str] = None
    mileage_at_repair: Optional[int] = None
    status: str
    purchase_id: Optional[int] = None
    created_at: datetime
    created_by_id: Optional[int] = None
    attachments: List[RepairAttachmentOut] = []


# ─────────────────────── VehicleOdometer ───────────────────────

class OdometerCreate(BaseModel):
    vehicle_id: int
    date: date
    odometer_km: int
    note: Optional[str] = None
    source: str = "manual"


class OdometerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    date: date
    odometer_km: int
    entered_by_id: Optional[int] = None
    note: Optional[str] = None
    source: str
    created_at: datetime


# ─────────────────────── FuelLog ───────────────────────

class FuelLogCreate(BaseModel):
    vehicle_id: int
    date: date
    liters: Optional[Decimal] = None
    price_per_liter: Optional[Decimal] = None
    total_amount: Optional[Decimal] = None
    fuel_type: Optional[str] = None
    receipt_attachment_id: Optional[int] = None
    note: Optional[str] = None
    source: str = "manual"


class FuelLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    date: date
    liters: Optional[Decimal] = None
    price_per_liter: Optional[Decimal] = None
    fuel_type: Optional[str] = None
    receipt_attachment_id: Optional[int] = None
    note: Optional[str] = None
    source: str
    created_at: datetime
    created_by_id: Optional[int] = None

    # Computed: total_amount = liters * price_per_liter if NULL
    total_amount: Optional[Decimal] = None

    @model_validator(mode="after")
    def compute_total(self) -> "FuelLogOut":
        if self.total_amount is None and self.liters and self.price_per_liter:
            self.total_amount = self.liters * self.price_per_liter
        return self


# ─────────────────────── ExternalDriver ───────────────────────

class ExternalDriverCreate(BaseModel):
    full_name: str
    phone: Optional[str] = None
    license_series: Optional[str] = None
    license_number: Optional[str] = None
    license_categories: Optional[str] = None
    license_issued_at: Optional[date] = None
    license_expires_at: Optional[date] = None
    medical_cert_expires_at: Optional[date] = None
    org_id: Optional[int] = None
    notes: Optional[str] = None


class ExternalDriverPatch(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    license_series: Optional[str] = None
    license_number: Optional[str] = None
    license_categories: Optional[str] = None
    license_issued_at: Optional[date] = None
    license_expires_at: Optional[date] = None
    medical_cert_expires_at: Optional[date] = None
    org_id: Optional[int] = None
    notes: Optional[str] = None


class ExternalDriverOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    phone: Optional[str] = None
    license_series: Optional[str] = None
    license_number: Optional[str] = None
    license_categories: Optional[str] = None
    license_issued_at: Optional[date] = None
    license_expires_at: Optional[date] = None
    medical_cert_expires_at: Optional[date] = None
    org_id: Optional[int] = None
    notes: Optional[str] = None
    created_at: datetime
    created_by_id: Optional[int] = None


# ─────────────────────── Trip ───────────────────────

class TripCreate(BaseModel):
    vehicle_id: int
    date: date
    driver_user_id: Optional[int] = None
    driver_external_id: Optional[int] = None
    route_from: Optional[str] = None
    route_to: Optional[str] = None
    purpose: Optional[str] = None
    odometer_start: Optional[int] = None
    odometer_finish: Optional[int] = None
    fuel_remaining_start: Optional[Decimal] = None
    fuel_remaining_finish: Optional[Decimal] = None
    fuel_issued_l: Optional[Decimal] = None
    cargo_name: Optional[str] = None
    cargo_weight_t: Optional[Decimal] = None
    status: str = "draft"
    # Phase 30: Waybill fields
    number: Optional[str] = None
    date_start: Optional[datetime] = None
    date_end: Optional[datetime] = None
    planned_mileage_km: Optional[int] = None
    dispatcher_id: Optional[int] = None
    cargo_description: Optional[str] = None
    passengers_count: Optional[int] = None


class TripPatch(BaseModel):
    date: Optional[date] = None
    driver_user_id: Optional[int] = None
    driver_external_id: Optional[int] = None
    route_from: Optional[str] = None
    route_to: Optional[str] = None
    purpose: Optional[str] = None
    odometer_start: Optional[int] = None
    odometer_finish: Optional[int] = None
    fuel_remaining_start: Optional[Decimal] = None
    fuel_remaining_finish: Optional[Decimal] = None
    fuel_issued_l: Optional[Decimal] = None
    cargo_name: Optional[str] = None
    cargo_weight_t: Optional[Decimal] = None
    status: Optional[str] = None
    docx_path: Optional[str] = None
    # Phase 30: Waybill fields
    number: Optional[str] = None
    date_start: Optional[datetime] = None
    date_end: Optional[datetime] = None
    planned_mileage_km: Optional[int] = None
    actual_mileage_km: Optional[int] = None
    dispatcher_id: Optional[int] = None
    cargo_description: Optional[str] = None
    passengers_count: Optional[int] = None
    pre_trip_mechanic_id: Optional[int] = None
    pre_trip_mechanic_inspected_at: Optional[datetime] = None
    pre_trip_mechanic_result: Optional[str] = None
    pre_trip_doctor_id: Optional[int] = None
    pre_trip_doctor_inspected_at: Optional[datetime] = None
    pre_trip_doctor_result: Optional[str] = None
    post_trip_mechanic_id: Optional[int] = None
    post_trip_mechanic_inspected_at: Optional[datetime] = None
    post_trip_mechanic_result: Optional[str] = None
    post_trip_doctor_id: Optional[int] = None
    post_trip_doctor_inspected_at: Optional[datetime] = None
    post_trip_doctor_result: Optional[str] = None
    driver_signature: Optional[str] = None
    driver_signed_at: Optional[datetime] = None


class TripOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    date: date
    driver_user_id: Optional[int] = None
    driver_external_id: Optional[int] = None
    route_from: Optional[str] = None
    route_to: Optional[str] = None
    purpose: Optional[str] = None
    odometer_start: Optional[int] = None
    odometer_finish: Optional[int] = None
    fuel_remaining_start: Optional[Decimal] = None
    fuel_remaining_finish: Optional[Decimal] = None
    fuel_issued_l: Optional[Decimal] = None
    cargo_name: Optional[str] = None
    cargo_weight_t: Optional[Decimal] = None
    docx_path: Optional[str] = None
    status: str
    created_at: datetime
    created_by_id: Optional[int] = None
    # Phase 30: Waybill fields
    number: Optional[str] = None
    date_start: Optional[datetime] = None
    date_end: Optional[datetime] = None
    planned_mileage_km: Optional[int] = None
    actual_mileage_km: Optional[int] = None
    dispatcher_id: Optional[int] = None
    cargo_description: Optional[str] = None
    passengers_count: Optional[int] = None
    pre_trip_mechanic_id: Optional[int] = None
    pre_trip_mechanic_inspected_at: Optional[datetime] = None
    pre_trip_mechanic_result: Optional[str] = None
    pre_trip_doctor_id: Optional[int] = None
    pre_trip_doctor_inspected_at: Optional[datetime] = None
    pre_trip_doctor_result: Optional[str] = None
    post_trip_mechanic_id: Optional[int] = None
    post_trip_mechanic_inspected_at: Optional[datetime] = None
    post_trip_mechanic_result: Optional[str] = None
    post_trip_doctor_id: Optional[int] = None
    post_trip_doctor_inspected_at: Optional[datetime] = None
    post_trip_doctor_result: Optional[str] = None
    driver_signed_at: Optional[datetime] = None


# ─────────────────────── VehiclePass (2026-09) ───────────────────────

class VehiclePassOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    name: str
    status: Optional[str] = None
    expires_at: Optional[date] = None
    note: Optional[str] = None


class VehiclePassCreate(BaseModel):
    vehicle_id: int
    name: str
    status: Optional[str] = None
    expires_at: Optional[date] = None
    note: Optional[str] = None


class VehiclePassPatch(BaseModel):
    name: Optional[str] = None
    status: Optional[str] = None
    expires_at: Optional[date] = None
    note: Optional[str] = None


class VehiclePassCopyRequest(BaseModel):
    source_vehicle_id: int
    target_vehicle_id: int
    replace: bool = False  # False (по умолчанию) = merge по имени, True = заменить набор цели целиком
