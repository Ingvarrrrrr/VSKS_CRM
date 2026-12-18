"""Pydantic-схемы модуля «Прогноз расходов»."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

SourceType = Literal["fadm_excel", "crm_excel", "crm_feo_excel", "subsidy"]
ForecastItemType = Literal["goods", "services", "payroll", "other"]
ForecastMode = Literal["history", "uniform", "event", "manual"]


class ForecastParsedItemOut(BaseModel):
    temp_id: str
    parent_temp_id: Optional[str] = None
    sort_order: int = 0
    code: Optional[str] = None
    name: str
    level: int = 1
    is_group: bool = False
    item_type: ForecastItemType = "other"
    default_mode: ForecastMode = "history"
    annual_plan: float = 0.0
    raw_note: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    source_sheet: Optional[str] = None


class ForecastPreviewOut(BaseModel):
    source_type: str
    target_year: Optional[int] = None
    detected_years: List[int] = Field(default_factory=list)
    detected_currency_unit: Literal["rub", "thousand_rub"] = "rub"
    unit_multiplier: float = 1.0
    sheets_used: List[str] = Field(default_factory=list)
    items_count: int = 0
    total_amount: float = 0.0
    preview_items: List[ForecastParsedItemOut] = Field(default_factory=list)
    items: List[ForecastParsedItemOut]
    total_annual_plan: float = 0.0
    warnings: List[str] = Field(default_factory=list)


class ForecastItemCreateIn(BaseModel):
    temp_id: Optional[str] = None
    parent_temp_id: Optional[str] = None
    sort_order: int = 0
    code: Optional[str] = None
    name: str
    level: int = 1
    is_group: bool = False
    item_type: ForecastItemType = "other"
    annual_plan: float = 0.0
    mode: ForecastMode = "history"
    matched_category_ids: List[int] = Field(default_factory=list)
    contracting_months: Optional[List[float]] = None
    payment_months: Optional[List[float]] = None
    event_quarter: Optional[int] = Field(None, ge=1, le=4)
    event_month: Optional[int] = Field(None, ge=1, le=12)
    advance_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    raw_note: Optional[str] = None


class ForecastCreateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=500)
    target_year: int = Field(..., ge=2000, le=2100)
    source_type: SourceType
    target_subsidy_id: Optional[int] = None
    source_subsidy_ids: List[int] = Field(default_factory=list)
    year_weights: Dict[str, float] = Field(default_factory=dict)
    exclude_payroll: bool = False
    items: Optional[List[ForecastItemCreateIn]] = None

    @field_validator("year_weights", mode="before")
    @classmethod
    def _coerce_year_keys(cls, v: Any) -> Dict[str, float]:
        if not v:
            return {}
        return {str(k): float(val) for k, val in dict(v).items()}


class ForecastItemPatchIn(BaseModel):
    mode: Optional[ForecastMode] = None
    item_type: Optional[ForecastItemType] = None
    annual_plan: Optional[float] = Field(None, ge=0.0)
    matched_category_ids: Optional[List[int]] = None
    contracting_months: Optional[List[float]] = None
    payment_months: Optional[List[float]] = None
    event_quarter: Optional[int] = Field(None, ge=1, le=4)
    event_month: Optional[int] = Field(None, ge=1, le=12)
    advance_percent: Optional[float] = Field(None, ge=0.0, le=100.0)
    payment_lag_months: int = Field(1, ge=0, le=11)
    save_mapping: bool = True

    @field_validator("contracting_months", "payment_months")
    @classmethod
    def _check_12_months(cls, v: Optional[List[float]]) -> Optional[List[float]]:
        if v is not None and len(v) != 12:
            raise ValueError("Ожидается ровно 12 значений по месяцам")
        return v


class ForecastRecalculateIn(BaseModel):
    source_subsidy_ids: Optional[List[int]] = None
    year_weights: Optional[Dict[str, float]] = None
    exclude_payroll: Optional[bool] = None
    rematch_all: bool = False
    use_semantic: Optional[bool] = None

    @field_validator("year_weights", mode="before")
    @classmethod
    def _coerce_year_keys(cls, v: Any) -> Optional[Dict[str, float]]:
        if v is None:
            return None
        return {str(k): float(val) for k, val in dict(v).items()}


class ForecastItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    forecast_id: int
    parent_id: Optional[int] = None
    sort_order: int = 0
    code: Optional[str] = None
    name: str
    level: int = 1
    is_group: bool = False
    item_type: str = "other"
    annual_plan: float = 0.0
    mode: str = "history"
    matched_category_ids: List[int] = Field(default_factory=list)
    matched_category_names: List[str] = Field(default_factory=list)
    match_confidence: Optional[float] = None
    match_reason: Optional[str] = None
    contracting_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    payment_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    contracting_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    payment_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    contracting_total: float = 0.0
    payment_total: float = 0.0
    balance_warning: Optional[str] = None
    timing_warning: Optional[str] = None
    raw_note: Optional[str] = None


class ForecastTypeSummaryOut(BaseModel):
    annual_plan: float = 0.0
    contracting_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    payment_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    contracting_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    payment_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    contracting_total: float = 0.0
    payment_total: float = 0.0


class ForecastSummaryOut(BaseModel):
    total_annual_plan: float = 0.0
    contracting_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    payment_months: List[float] = Field(default_factory=lambda: [0.0] * 12)
    contracting_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    payment_quarters: List[float] = Field(default_factory=lambda: [0.0] * 4)
    contracting_total: float = 0.0
    payment_total: float = 0.0
    by_type: Dict[str, ForecastTypeSummaryOut] = Field(default_factory=dict)
    balance_warning: bool = False
    timing_warning: bool = False
    warnings: List[str] = Field(default_factory=list)


class ForecastPeriodItemOut(BaseModel):
    item_id: int
    code: Optional[str] = None
    name: str
    parent_name: Optional[str] = None
    item_type: str
    mode: str
    contracting: float
    payment: float
    cumulative_gap: float
    match_reason: Optional[str] = None


class ForecastMonthNodeOut(BaseModel):
    month: int
    month_name: str
    label: str
    contracting: float
    payment: float
    cumulative_gap: float
    items: List[ForecastPeriodItemOut] = Field(default_factory=list)


class ForecastQuarterNodeOut(BaseModel):
    quarter: int
    label: str
    contracting: float
    payment: float
    cumulative_gap: float
    months: List[ForecastMonthNodeOut] = Field(default_factory=list)


class ForecastSourceSubsidyOut(BaseModel):
    id: int
    name: str
    year: int
    weight: float = 1.0


class BaseYearMeta(BaseModel):
    subsidy_id: int
    name: str
    year: int
    weight: float = 1.0
    total_base: float = 0.0
    goods_base: float = 0.0
    services_base: float = 0.0
    base_source: Literal["budget", "fact"] = "fact"


class BasePeriodComparisonRow(BaseModel):
    key: str
    label: str
    quarter: int
    month: Optional[int] = None
    is_quarter: bool = False
    forecast_contracting: float = 0.0
    forecast_contracting_pct: float = 0.0
    base_avg_contracting_pct: float = 0.0
    base_by_year_contracting_pct: Dict[str, float] = Field(default_factory=dict)
    forecast_payment: float = 0.0
    forecast_payment_pct: float = 0.0
    base_avg_payment_pct: float = 0.0
    base_by_year_payment_pct: Dict[str, float] = Field(default_factory=dict)
    explanation: str = ""


class BaseTypeQuarterRow(BaseModel):
    item_type: str
    item_type_label: str
    quarter: int
    period_label: str
    annual_plan: float = 0.0
    forecast_contracting: float = 0.0
    forecast_contracting_pct: float = 0.0
    base_avg_contracting_pct: float = 0.0
    base_by_year_contracting_pct: Dict[str, float] = Field(default_factory=dict)
    forecast_payment: float = 0.0
    forecast_payment_pct: float = 0.0
    base_avg_payment_pct: float = 0.0
    base_by_year_payment_pct: Dict[str, float] = Field(default_factory=dict)
    explanation: str = ""


class BaseItemComparison(BaseModel):
    item_id: int
    base_annual_amount: float = 0.0
    forecast_q_contracting_pct: List[float] = Field(default_factory=lambda: [0.0] * 4)
    forecast_q_payment_pct: List[float] = Field(default_factory=lambda: [0.0] * 4)
    base_q_contracting_pct: List[float] = Field(default_factory=lambda: [0.0] * 4)
    base_q_payment_pct: List[float] = Field(default_factory=lambda: [0.0] * 4)
    explanation: str = ""


class BaseComparisonOut(BaseModel):
    annual_plan: float = 0.0
    years: List[BaseYearMeta] = Field(default_factory=list)
    periods_cumulative: List[BasePeriodComparisonRow] = Field(default_factory=list)
    by_type_cumulative: List[BaseTypeQuarterRow] = Field(default_factory=list)
    by_item: Dict[str, BaseItemComparison] = Field(default_factory=dict)


class ForecastListItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    org_id: Optional[int] = None
    created_by_id: Optional[int] = None
    name: str
    target_year: int
    source_type: str
    target_subsidy_id: Optional[int] = None
    source_subsidy_ids: List[int] = Field(default_factory=list)
    year_weights: Dict[str, float] = Field(default_factory=dict)
    exclude_payroll: bool = False
    total_annual_plan: float = 0.0
    total_contracting: float = 0.0
    total_payment: float = 0.0
    items_count: int = 0
    created_at: datetime
    updated_at: datetime


class ForecastDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    org_id: Optional[int] = None
    created_by_id: Optional[int] = None
    name: str
    target_year: int
    source_type: str
    target_subsidy_id: Optional[int] = None
    source_subsidy_ids: List[int] = Field(default_factory=list)
    year_weights: Dict[str, float] = Field(default_factory=dict)
    exclude_payroll: bool = False
    total_annual_plan: float = 0.0
    total_contracting: float = 0.0
    total_payment: float = 0.0
    items_count: int = 0
    warnings: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    items: List[ForecastItemOut]
    summary: ForecastSummaryOut
    by_period: List[ForecastQuarterNodeOut]
    source_subsidies: List[ForecastSourceSubsidyOut] = Field(default_factory=list)
    base_comparison: Optional[BaseComparisonOut] = None
