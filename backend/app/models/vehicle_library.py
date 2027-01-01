"""Глобальная (кросс-организационная) библиотека автомобилей: руководства PDF и 3D-сканы."""
from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class VehicleLibraryModel(Base):
    """Карточка модели автомобиля в общей библиотеке (доступна всем организациям)."""

    __tablename__ = "vehicle_library_models"

    id = Column(Integer, primary_key=True, index=True)
    brand = Column(String(100), nullable=False)
    model = Column(String(150), nullable=False)
    generation = Column(String(100), nullable=True)
    normalized_key = Column(String(260), unique=True, index=True, nullable=False)
    body_type = Column(String(100), nullable=True)

    created_by_user_id = Column(Integer, nullable=True)
    created_by_org_id = Column(Integer, nullable=True)
    created_by_org_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    manuals = relationship(
        "VehicleManual",
        back_populates="library_model",
        cascade="all, delete-orphan",
        order_by="VehicleManual.created_at.desc()",
    )
    scans = relationship(
        "Vehicle3DScan",
        back_populates="library_model",
        cascade="all, delete-orphan",
        order_by="Vehicle3DScan.created_at.desc()",
    )
    guides = relationship(
        "VehicleRepairGuide",
        back_populates="library_model",
        cascade="all, delete-orphan",
        order_by="VehicleRepairGuide.created_at.asc(), VehicleRepairGuide.id.asc()",
    )


class VehicleManual(Base):
    """PDF-руководство/схема/каталог по модели автомобиля."""

    __tablename__ = "vehicle_manuals"

    id = Column(Integer, primary_key=True, index=True)
    library_model_id = Column(
        Integer,
        ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(255), nullable=False)
    manual_type = Column(String(40), nullable=False, default="owner", server_default="owner")
    file_name = Column(String(255), nullable=False)
    stored_path = Column(String(500), nullable=False)
    file_size = Column(BigInteger, nullable=False)
    sha256 = Column(String(64), nullable=False, index=True)
    page_count = Column(Integer, nullable=False, default=0, server_default="0")

    uploaded_by_user_id = Column(Integer, nullable=True)
    uploaded_by_org_id = Column(Integer, nullable=True)
    uploaded_by_org_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    library_model = relationship("VehicleLibraryModel", back_populates="manuals")
    pages = relationship(
        "VehicleManualPage",
        back_populates="manual",
        cascade="all, delete-orphan",
        order_by="VehicleManualPage.page_number.asc()",
    )


class VehicleManualPage(Base):
    """Проиндексированный текст страницы PDF-руководства для поиска."""

    __tablename__ = "vehicle_manual_pages"

    id = Column(Integer, primary_key=True, index=True)
    manual_id = Column(
        Integer,
        ForeignKey("vehicle_manuals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_number = Column(Integer, nullable=False)
    text_content = Column(Text, nullable=False)

    manual = relationship("VehicleManual", back_populates="pages")


class Vehicle3DScan(Base):
    """Пользовательский 3D-скан автомобиля или узла (.glb/.gltf/.obj)."""

    __tablename__ = "vehicle_3d_scans"

    id = Column(Integer, primary_key=True, index=True)
    library_model_id = Column(
        Integer,
        ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title = Column(String(255), nullable=False)
    scan_scope = Column(String(40), nullable=False, default="exterior", server_default="exterior")
    source_app = Column(String(60), nullable=True)
    file_name = Column(String(255), nullable=False)
    stored_path = Column(String(500), nullable=False)
    original_size = Column(BigInteger, nullable=False)
    compressed_size = Column(BigInteger, nullable=False)
    is_draco = Column(Boolean, nullable=False, default=False, server_default="false")
    sha256 = Column(String(64), nullable=False, index=True)

    uploaded_by_user_id = Column(Integer, nullable=True)
    uploaded_by_org_id = Column(Integer, nullable=True)
    uploaded_by_org_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    library_model = relationship("VehicleLibraryModel", back_populates="scans")


class VehicleRepairGuide(Base):
    """Пошаговое 3D-руководство по ремонту/ТО для модели автомобиля."""

    __tablename__ = "vehicle_repair_guides"
    __table_args__ = (
        UniqueConstraint("library_model_id", "slug", name="uq_vehicle_repair_guides_model_slug"),
    )

    id = Column(Integer, primary_key=True, index=True)
    library_model_id = Column(
        Integer,
        ForeignKey("vehicle_library_models.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug = Column(String(120), nullable=False)
    title = Column(String(255), nullable=False)
    category = Column(String(60), nullable=False, default="other", server_default="other")
    difficulty = Column(String(30), nullable=False, default="medium", server_default="medium")
    estimated_minutes = Column(Integer, nullable=True)
    summary = Column(Text, nullable=True)
    source_label = Column(String(200), nullable=True)
    tools_json = Column(JSON, nullable=False, default=list)
    parts_json = Column(JSON, nullable=False, default=list)
    steps_json = Column(JSON, nullable=False, default=list)

    created_by_user_id = Column(Integer, nullable=True)
    created_by_org_id = Column(Integer, nullable=True)
    created_by_org_name = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    library_model = relationship("VehicleLibraryModel", back_populates="guides")
