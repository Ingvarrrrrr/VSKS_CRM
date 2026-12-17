"""Модели БД для модуля «Прогноз расходов» (budget_forecasts)."""
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import backref, relationship

from app.database import Base


class BudgetForecast(Base):
    __tablename__ = "budget_forecasts"

    id = Column(Integer, primary_key=True, index=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    name = Column(String(500), nullable=False)
    target_year = Column(Integer, nullable=False)
    source_type = Column(String(50), nullable=False)  # fadm_excel | crm_feo_excel | subsidy
    target_subsidy_id = Column(Integer, ForeignKey("subsidies.id", ondelete="SET NULL"), nullable=True)
    source_subsidy_ids = Column(JSON, nullable=False, default=list)
    year_weights = Column(JSON, nullable=False, default=dict)
    exclude_payroll = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    items = relationship(
        "BudgetForecastItem",
        back_populates="forecast",
        cascade="all, delete-orphan",
        order_by="BudgetForecastItem.sort_order, BudgetForecastItem.id",
    )


class BudgetForecastItem(Base):
    __tablename__ = "budget_forecast_items"

    id = Column(Integer, primary_key=True, index=True)
    forecast_id = Column(Integer, ForeignKey("budget_forecasts.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("budget_forecast_items.id", ondelete="CASCADE"), nullable=True, index=True)
    sort_order = Column(Integer, nullable=False, default=0)
    code = Column(String(100), nullable=True)
    name = Column(String(1000), nullable=False)
    level = Column(Integer, nullable=False, default=1)
    is_group = Column(Boolean, nullable=False, default=False, server_default="false")
    item_type = Column(String(30), nullable=False, default="other")  # goods | services | payroll | other
    annual_plan = Column(Numeric(15, 2), nullable=False, default=0)
    mode = Column(String(30), nullable=False, default="history")  # history | uniform | event | manual
    matched_category_ids = Column(JSON, nullable=False, default=list)
    matched_category_names = Column(JSON, nullable=False, default=list)
    match_confidence = Column(Float, nullable=True)
    match_reason = Column(Text, nullable=True)
    contracting_months = Column(JSON, nullable=False, default=list)  # 12 floats
    payment_months = Column(JSON, nullable=False, default=list)      # 12 floats
    raw_note = Column(Text, nullable=True)

    forecast = relationship("BudgetForecast", back_populates="items")
    parent = relationship(
        "BudgetForecastItem",
        remote_side=[id],
        backref=backref("children", cascade="all, delete-orphan"),
    )


class FeoForecastMapping(Base):
    __tablename__ = "feo_forecast_mappings"
    __table_args__ = (
        UniqueConstraint("org_id", "normalized_name", name="uq_feo_forecast_mappings_org_name"),
    )

    id = Column(Integer, primary_key=True, index=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    normalized_name = Column(String(500), nullable=False, index=True)
    matched_category_ids = Column(JSON, nullable=False, default=list)
    matched_category_names = Column(JSON, nullable=False, default=list)
    item_type = Column(String(30), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
