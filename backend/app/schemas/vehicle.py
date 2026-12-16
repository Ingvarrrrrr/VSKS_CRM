"""
Pydantic v2 schemas for Vehicle Fleet module — Plan 29-01, Phase 29.

Decisions covered: D-04, D-06, D-07, D-08, D-10, D-11, D-12, D-13, D-15, D-18.

Schema hierarchy:
  VehicleCreate / VehiclePatch / VehicleOut / VehicleListItem
  VehicleAttachmentOut
  RepairOut / RepairCreate / RepairPatch
  OdometerOut / OdometerCreate
  FuelLogOut / FuelLogCreate
  TripOut / TripCreate
  ExternalDriverOut / ExternalDriverCreate
  FieldHistoryOut
"""
from __future__ import annotations
from pydantic import BaseModel, ConfigDict, Field, field_validator
import re
from typing import Optional, List, Any, Dict
from datetime import date, datetime

from app.schemas.vehicle_children import (
    VehicleAttachmentOut,
    FieldHistoryOut,
    RepairAttachmentOut,
    RepairCreate,
    RepairPatch,
    RepairOut,
    OdometerCreate,
    OdometerOut,
    FuelLogCreate,
    FuelLogOut,
    ExternalDriverCreate,
    ExternalDriverPatch,
    ExternalDriverOut,
    TripCreate,
    TripPatch,
    TripOut,
    VehiclePassOut,
    VehiclePassCreate,
    VehiclePassPatch,
    VehiclePassCopyRequest,
)


# ─────────────────────── Vehicle ───────────────────────

class VehicleTransferHistoryOut(BaseModel):
    """История передач ТС — Phase 29.3."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_id: int
    from_owner_org_id: Optional[int] = None
    to_owner_org_id: Optional[int] = None
    from_assigned_org_id: Optional[int] = None
    to_assigned_org_id: Optional[int] = None
    from_assigned_text: Optional[str] = None
    to_assigned_text: Optional[str] = None
    basis: Optional[str] = None
    doc_number: Optional[str] = None
    doc_date: Optional[date] = None
    comment: Optional[str] = None
    changed_at: datetime
    changed_by_user_id: Optional[int] = None


class VehicleCreate(BaseModel):
    owner_org_id: int
    assigned_org_id: Optional[int] = None
    assigned_text: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    vin: Optional[str] = None
    # Автоблок (2026-09): гос. номер необязателен — машина может быть куплена, но
    # ещё не поставлена на учёт. Опознаётся по VIN, если номера нет.
    plate: Optional[str] = None
    force: bool = False  # позволяет создать ТС с дублирующим VIN после подтверждения
    registered_at: Optional[date] = None
    insurance_until: Optional[date] = None
    type: Optional[str] = None
    state: Optional[str] = "working"
    fuel_type: Optional[str] = None
    fuel_norm_summer: Optional[float] = None
    fuel_norm_winter: Optional[float] = None
    has_tracker: Optional[bool] = None
    akb_ok: Optional[bool] = None
    has_radio: Optional[bool] = None
    mirrors_ok: Optional[bool] = None
    has_keys: Optional[bool] = None
    has_first_aid_kit: Optional[bool] = None
    has_spare_wheel: Optional[bool] = None
    has_extinguisher: Optional[bool] = None
    next_to_km: Optional[int] = None
    current_odometer_km: Optional[int] = None
    props: Optional[Dict[str, Any]] = Field(default_factory=dict)
    # Extended Голичков registry fields (Plan 29-3a2)
    year_of_manufacture: Optional[int] = None
    last_to_mileage_km: Optional[int] = None
    last_to_date: Optional[date] = None
    pts_number: Optional[str] = None
    sts_number: Optional[str] = None
    tech_inspection_until: Optional[date] = None
    purchase_info: Optional[str] = None
    # Phase 29.3: assignment + engine
    assignment_basis: Optional[str] = None
    assignment_doc_number: Optional[str] = None
    assignment_doc_date: Optional[date] = None
    engine_power_hp: Optional[int] = None
    engine_volume_l: Optional[float] = None
    # Автоблок: полный реестр полей ТС (см. AUTOBLOCK_FIELDS_SPEC.md §1)
    body_type: Optional[str] = None
    pts_category: Optional[str] = None
    insurance_company: Optional[str] = None
    insurance_policy_number: Optional[str] = None
    ownership_basis: Optional[str] = None
    ownership_doc_number: Optional[str] = None
    ownership_doc_date: Optional[date] = None
    owner_since: Optional[date] = None
    location_city: Optional[str] = None
    location_address: Optional[str] = None
    home_base_city: Optional[str] = None
    responsible_name: Optional[str] = None
    pts_kind: Optional[str] = None
    sts_issued_at: Optional[date] = None
    tech_inspection_status: Optional[str] = None
    tech_inspection_last_date: Optional[date] = None
    pass_zo: Optional[str] = None
    pass_zo_until: Optional[date] = None
    pass_ho: Optional[str] = None
    pass_ho_until: Optional[date] = None
    pass_dnr: Optional[str] = None
    pass_dnr_until: Optional[date] = None
    pass_lnr: Optional[str] = None
    pass_lnr_until: Optional[date] = None
    pass_moscow: Optional[str] = None
    pass_moscow_until: Optional[date] = None
    has_spare_tires: Optional[bool] = None
    tires_condition: Optional[str] = None
    has_mirrors: Optional[bool] = None
    first_aid_kit_until: Optional[date] = None
    extinguisher_check_date: Optional[date] = None
    tracker_paid_until: Optional[date] = None
    has_tachograph: Optional[bool] = None
    tachograph_check_date: Optional[date] = None
    repair_required: Optional[bool] = None
    tech_condition_info: Optional[str] = None
    # 2026-09: брендирование — признак Да/Нет отдельно от состояния (props.branding)
    has_branding: Optional[bool] = None
    # 2026-09: резина — летний/зимний комплект (радиус/профиль/состояние)
    tires_summer_radius: Optional[str] = None
    tires_summer_profile: Optional[str] = None
    tires_summer_condition: Optional[str] = None
    tires_winter_radius: Optional[str] = None
    tires_winter_profile: Optional[str] = None
    tires_winter_condition: Optional[str] = None

    @field_validator('plate', mode='before')
    @classmethod
    def _normalize_plate(cls, v):
        if v is None:
            return v
        if not isinstance(v, str):
            return v
        return re.sub(r'\s+', '', v).upper()

    @field_validator('vin', mode='before')
    @classmethod
    def _normalize_vin(cls, v):
        if v is None:
            return v
        if not isinstance(v, str) or not v.strip():
            return None
        return re.sub(r'\s+', '', v).upper()


class VehiclePatch(BaseModel):
    """Все поля Optional для PATCH (partial update)."""
    owner_org_id: Optional[int] = None
    assigned_org_id: Optional[int] = None
    assigned_text: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    vin: Optional[str] = None
    plate: Optional[str] = None
    registered_at: Optional[date] = None
    insurance_until: Optional[date] = None
    type: Optional[str] = None
    state: Optional[str] = None
    fuel_type: Optional[str] = None
    fuel_norm_summer: Optional[float] = None
    fuel_norm_winter: Optional[float] = None
    has_tracker: Optional[bool] = None
    akb_ok: Optional[bool] = None
    has_radio: Optional[bool] = None
    mirrors_ok: Optional[bool] = None
    has_keys: Optional[bool] = None
    has_first_aid_kit: Optional[bool] = None
    has_spare_wheel: Optional[bool] = None
    has_extinguisher: Optional[bool] = None
    next_to_km: Optional[int] = None
    current_odometer_km: Optional[int] = None
    props: Optional[Dict[str, Any]] = None
    # Extended Голичков registry fields (Plan 29-3a2)
    year_of_manufacture: Optional[int] = None
    last_to_mileage_km: Optional[int] = None
    last_to_date: Optional[date] = None
    pts_number: Optional[str] = None
    sts_number: Optional[str] = None
    tech_inspection_until: Optional[date] = None
    purchase_info: Optional[str] = None
    # Phase 29.3: assignment + engine
    assignment_basis: Optional[str] = None
    assignment_doc_number: Optional[str] = None
    assignment_doc_date: Optional[date] = None
    engine_power_hp: Optional[int] = None
    engine_volume_l: Optional[float] = None
    # Автоблок: полный реестр полей ТС (см. AUTOBLOCK_FIELDS_SPEC.md §1)
    body_type: Optional[str] = None
    pts_category: Optional[str] = None
    insurance_company: Optional[str] = None
    insurance_policy_number: Optional[str] = None
    ownership_basis: Optional[str] = None
    ownership_doc_number: Optional[str] = None
    ownership_doc_date: Optional[date] = None
    owner_since: Optional[date] = None
    location_city: Optional[str] = None
    location_address: Optional[str] = None
    home_base_city: Optional[str] = None
    responsible_name: Optional[str] = None
    pts_kind: Optional[str] = None
    sts_issued_at: Optional[date] = None
    tech_inspection_status: Optional[str] = None
    tech_inspection_last_date: Optional[date] = None
    pass_zo: Optional[str] = None
    pass_zo_until: Optional[date] = None
    pass_ho: Optional[str] = None
    pass_ho_until: Optional[date] = None
    pass_dnr: Optional[str] = None
    pass_dnr_until: Optional[date] = None
    pass_lnr: Optional[str] = None
    pass_lnr_until: Optional[date] = None
    pass_moscow: Optional[str] = None
    pass_moscow_until: Optional[date] = None
    has_spare_tires: Optional[bool] = None
    tires_condition: Optional[str] = None
    has_mirrors: Optional[bool] = None
    first_aid_kit_until: Optional[date] = None
    extinguisher_check_date: Optional[date] = None
    tracker_paid_until: Optional[date] = None
    has_tachograph: Optional[bool] = None
    tachograph_check_date: Optional[date] = None
    repair_required: Optional[bool] = None
    tech_condition_info: Optional[str] = None
    # 2026-09: брендирование — признак Да/Нет отдельно от состояния (props.branding)
    has_branding: Optional[bool] = None
    # 2026-09: резина — летний/зимний комплект (радиус/профиль/состояние)
    tires_summer_radius: Optional[str] = None
    tires_summer_profile: Optional[str] = None
    tires_summer_condition: Optional[str] = None
    tires_winter_radius: Optional[str] = None
    tires_winter_profile: Optional[str] = None
    tires_winter_condition: Optional[str] = None

    @field_validator('plate', mode='before')
    @classmethod
    def _normalize_plate(cls, v):
        if v is None:
            return v
        if not isinstance(v, str):
            return v
        return re.sub(r'\s+', '', v).upper()

    @field_validator('vin', mode='before')
    @classmethod
    def _normalize_vin(cls, v):
        if v is None:
            return v
        if not isinstance(v, str) or not v.strip():
            return None
        return re.sub(r'\s+', '', v).upper()


class VehicleOut(BaseModel):
    """Полная карточка ТС."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_org_id: int
    owner_org_name: Optional[str] = None
    owner_org_color: Optional[str] = None
    assigned_org_id: Optional[int] = None
    assigned_org_name: Optional[str] = None
    assigned_org_color: Optional[str] = None
    assigned_text: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    vin: Optional[str] = None
    plate: Optional[str] = None  # 2026-09: гос. номер необязателен
    registered_at: Optional[date] = None
    insurance_until: Optional[date] = None
    type: Optional[str] = None
    state: Optional[str] = None
    fuel_type: Optional[str] = None
    fuel_norm_summer: Optional[float] = None
    fuel_norm_winter: Optional[float] = None
    has_tracker: Optional[bool] = None
    akb_ok: Optional[bool] = None
    has_radio: Optional[bool] = None
    mirrors_ok: Optional[bool] = None
    has_keys: Optional[bool] = None
    has_first_aid_kit: Optional[bool] = None
    has_spare_wheel: Optional[bool] = None
    has_extinguisher: Optional[bool] = None
    next_to_km: Optional[int] = None
    current_odometer_km: Optional[int] = None
    props: Dict[str, Any] = Field(default_factory=dict)
    # Extended Голичков registry fields (Plan 29-3a2)
    year_of_manufacture: Optional[int] = None
    last_to_mileage_km: Optional[int] = None
    last_to_date: Optional[date] = None
    pts_number: Optional[str] = None
    sts_number: Optional[str] = None
    tech_inspection_until: Optional[date] = None
    purchase_info: Optional[str] = None
    # Phase 29.3: assignment + engine
    assignment_basis: Optional[str] = None
    assignment_doc_number: Optional[str] = None
    assignment_doc_date: Optional[date] = None
    engine_power_hp: Optional[int] = None
    engine_volume_l: Optional[float] = None
    # Автоблок: полный реестр полей ТС (см. AUTOBLOCK_FIELDS_SPEC.md §1)
    body_type: Optional[str] = None
    pts_category: Optional[str] = None
    insurance_company: Optional[str] = None
    insurance_policy_number: Optional[str] = None
    ownership_basis: Optional[str] = None
    ownership_doc_number: Optional[str] = None
    ownership_doc_date: Optional[date] = None
    owner_since: Optional[date] = None
    location_city: Optional[str] = None
    location_address: Optional[str] = None
    home_base_city: Optional[str] = None
    responsible_name: Optional[str] = None
    pts_kind: Optional[str] = None
    sts_issued_at: Optional[date] = None
    tech_inspection_status: Optional[str] = None
    tech_inspection_last_date: Optional[date] = None
    pass_zo: Optional[str] = None
    pass_zo_until: Optional[date] = None
    pass_ho: Optional[str] = None
    pass_ho_until: Optional[date] = None
    pass_dnr: Optional[str] = None
    pass_dnr_until: Optional[date] = None
    pass_lnr: Optional[str] = None
    pass_lnr_until: Optional[date] = None
    pass_moscow: Optional[str] = None
    pass_moscow_until: Optional[date] = None
    has_spare_tires: Optional[bool] = None
    tires_condition: Optional[str] = None
    has_mirrors: Optional[bool] = None
    first_aid_kit_until: Optional[date] = None
    extinguisher_check_date: Optional[date] = None
    tracker_paid_until: Optional[date] = None
    has_tachograph: Optional[bool] = None
    tachograph_check_date: Optional[date] = None
    repair_required: Optional[bool] = None
    tech_condition_info: Optional[str] = None
    # 2026-09: брендирование — признак Да/Нет отдельно от состояния (props.branding)
    has_branding: Optional[bool] = None
    # 2026-09: резина — летний/зимний комплект (радиус/профиль/состояние)
    tires_summer_radius: Optional[str] = None
    tires_summer_profile: Optional[str] = None
    tires_summer_condition: Optional[str] = None
    tires_winter_radius: Optional[str] = None
    tires_winter_profile: Optional[str] = None
    tires_winter_condition: Optional[str] = None
    # Автоблок: вычисляемые read-only поля (не колонки) — ИНН собственника/эксплуатанта
    owner_inn: Optional[str] = None
    operator_inn: Optional[str] = None
    # 3D-превью модели ТС (vehicle_model_images.py)
    model_image_id: Optional[str] = None
    model_image_url: Optional[str] = None
    # Phase 30: computed station fields
    current_station_id: Optional[int] = None
    current_station_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    attachments: List[VehicleAttachmentOut] = []
    repairs: List[RepairOut] = []
    odometer_entries: List[OdometerOut] = []
    fuel_logs: List[FuelLogOut] = []
    trips: List[TripOut] = []
    field_history: List[FieldHistoryOut] = []
    transfer_history: List["VehicleTransferHistoryOut"] = []
    passes: List["VehiclePassOut"] = []


class VehicleListItem(BaseModel):
    """Минимальный набор полей для списка ТС (без тяжёлых relationship'ов)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_org_id: int
    owner_org_name: Optional[str] = None
    owner_org_color: Optional[str] = None
    assigned_org_id: Optional[int] = None
    assigned_org_name: Optional[str] = None
    assigned_org_color: Optional[str] = None
    assigned_text: Optional[str] = None
    # 2026-09: место нахождения ТС (география) — не путать с assigned_text (кто эксплуатирует)
    location_city: Optional[str] = None
    brand: Optional[str] = None
    model: Optional[str] = None
    color: Optional[str] = None
    plate: Optional[str] = None  # 2026-09: гос. номер необязателен
    type: Optional[str] = None
    # 2026-09: «Кузов» — тем же образом, что и location_city выше: список ТС
    # раньше не отдавал это поле вовсе, из-за чего иконка ТС в карточках
    # дашборда (VehicleCard.vue) рисовалась по «Типу ТС», а не по «Кузову»,
    # как в карточке ТС (VehicleDetailView.vue) — разъезд иконок одной машины.
    body_type: Optional[str] = None
    model_image_id: Optional[str] = None
    model_image_url: Optional[str] = None
    state: Optional[str] = None
    fuel_type: Optional[str] = None
    current_odometer_km: Optional[int] = None
    next_to_km: Optional[int] = None
    insurance_until: Optional[date] = None
    # Extended Голичков registry fields (Plan 29-3a2)
    year_of_manufacture: Optional[int] = None
    tech_inspection_until: Optional[date] = None
    pts_number: Optional[str] = None
    sts_number: Optional[str] = None
    purchase_info: Optional[str] = None
    # Phase 29.3: assignment + engine
    assignment_basis: Optional[str] = None
    assignment_doc_number: Optional[str] = None
    assignment_doc_date: Optional[date] = None
    engine_power_hp: Optional[int] = None
    engine_volume_l: Optional[float] = None
    # Phase 30: computed station fields
    current_station_id: Optional[int] = None
    current_station_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime
