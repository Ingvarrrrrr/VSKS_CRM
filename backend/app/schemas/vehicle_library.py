"""Pydantic v2 схемы для модуля «Общая библиотека автомобилей» (/api/vehicle-library)."""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ManualType = Literal["owner", "repair", "wiring", "parts", "other"]
ScanScope = Literal["exterior", "engine_bay", "underbody", "interior", "part"]
GuideCategory = Literal["fluids", "engine", "brakes", "electrical", "suspension", "body", "other"]
GuideDifficulty = Literal["easy", "medium", "hard"]


class VehicleLibraryModelCreate(BaseModel):
    brand: str = Field(..., min_length=1, max_length=100)
    model: str = Field(..., min_length=1, max_length=150)
    generation: Optional[str] = Field(default=None, max_length=100)
    body_type: Optional[str] = Field(default=None, max_length=100)


class VehicleManualOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    library_model_id: int
    title: str
    manual_type: str
    file_name: str
    file_size: int
    sha256: str
    page_count: int
    uploaded_by_user_id: Optional[int] = None
    uploaded_by_org_id: Optional[int] = None
    uploaded_by_org_name: Optional[str] = None
    created_at: datetime
    download_url: str


class VehicleScanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    library_model_id: int
    title: str
    scan_scope: str
    source_app: Optional[str] = None
    file_name: str
    original_size: int
    compressed_size: int
    is_draco: bool
    sha256: str
    uploaded_by_user_id: Optional[int] = None
    uploaded_by_org_id: Optional[int] = None
    uploaded_by_org_name: Optional[str] = None
    created_at: datetime
    file_url: str


class RepairGuidePart(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    part_number: Optional[str] = Field(default=None, max_length=120)
    qty: float = 1.0
    unit: str = Field(default="шт", max_length=32)
    note: Optional[str] = Field(default=None, max_length=400)


class RepairGuideStep(BaseModel):
    step_no: int = Field(..., ge=1)
    title: str = Field(..., min_length=1, max_length=255)
    instruction: str = Field(..., min_length=1)
    zone_id: Optional[str] = Field(default=None, max_length=80)
    part_label: Optional[str] = Field(default=None, max_length=160)
    focus_point: List[float] = Field(default_factory=lambda: [0.5, 0.4, 0.5], min_length=3, max_length=3)
    camera_offset: List[float] = Field(default_factory=lambda: [1.6, 1.0, 1.8], min_length=3, max_length=3)
    tools: List[str] = Field(default_factory=list)
    torque_nm: Optional[str] = Field(default=None, max_length=120)
    warning: Optional[str] = Field(default=None, max_length=500)
    hide_body: bool = False


class RepairGuideCreate(BaseModel):
    slug: Optional[str] = Field(default=None, max_length=120)
    title: str = Field(..., min_length=1, max_length=255)
    category: GuideCategory = "other"
    difficulty: GuideDifficulty = "medium"
    estimated_minutes: Optional[int] = Field(default=None, ge=1, le=10000)
    summary: Optional[str] = None
    source_label: Optional[str] = Field(default=None, max_length=200)
    tools: List[str] = Field(default_factory=list)
    parts: List[RepairGuidePart] = Field(default_factory=list)
    steps: List[RepairGuideStep] = Field(default_factory=list)


class RepairGuideOut(BaseModel):
    id: int
    library_model_id: int
    slug: str
    title: str
    category: str
    difficulty: str
    estimated_minutes: Optional[int] = None
    summary: Optional[str] = None
    source_label: Optional[str] = None
    tools: List[str] = []
    parts: List[RepairGuidePart] = []
    steps: List[RepairGuideStep] = []
    created_by_user_id: Optional[int] = None
    created_by_org_id: Optional[int] = None
    created_by_org_name: Optional[str] = None
    created_at: datetime


class RepairGuideListOut(BaseModel):
    items: List[RepairGuideOut]


class VehicleLibraryModelSummary(BaseModel):
    id: int
    brand: str
    model: str
    generation: Optional[str] = None
    body_type: Optional[str] = None
    manuals_count: int = 0
    scans_count: int = 0
    guides_count: int = 0
    created_by_org_name: Optional[str] = None
    created_at: datetime


class VehicleLibraryModelDetail(BaseModel):
    id: int
    brand: str
    model: str
    generation: Optional[str] = None
    body_type: Optional[str] = None
    created_by_org_name: Optional[str] = None
    created_at: datetime
    manuals: List[VehicleManualOut] = []
    scans: List[VehicleScanOut] = []
    guides: List[RepairGuideOut] = []


class DemoMazdaOut(BaseModel):
    model: VehicleLibraryModelDetail
    guides: List[RepairGuideOut]
    preview_3d_url: str
    preview_3d_label: str


class VehicleLibraryModelListOut(BaseModel):
    items: List[VehicleLibraryModelSummary]


class VehicleLibraryForVehicleOut(BaseModel):
    vehicle_brand: Optional[str] = None
    vehicle_model: Optional[str] = None
    matched_model: Optional[VehicleLibraryModelDetail] = None
    suggestions: List[VehicleLibraryModelSummary] = []
    all_models_count: int = 0


class VehicleManualSearchHit(BaseModel):
    manual_id: int
    manual_title: str
    page_number: int
    snippet: str


class VehicleManualSearchOut(BaseModel):
    items: List[VehicleManualSearchHit]
