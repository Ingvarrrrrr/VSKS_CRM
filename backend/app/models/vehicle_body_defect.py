"""Vehicle body 3D defect pin model — 3D garage module."""
from sqlalchemy import Column, Integer, String, Float, Text, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class VehicleBodyDefect(Base):
    """3D-пин дефекта/замечания на кузове ТС в 3D-гараже."""

    __tablename__ = "vehicle_body_defects"

    id = Column(Integer, primary_key=True, index=True)
    vehicle_id = Column(
        Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = Column(String(200), nullable=False)
    comment = Column(Text, nullable=True)
    zone = Column(String(120), nullable=True)
    severity = Column(String(20), nullable=False, default="medium", server_default="medium")
    status = Column(String(20), nullable=False, default="open", server_default="open")

    pos_x = Column(Float, nullable=False)
    pos_y = Column(Float, nullable=False)
    pos_z = Column(Float, nullable=False)
    normal_x = Column(Float, nullable=True)
    normal_y = Column(Float, nullable=True)
    normal_z = Column(Float, nullable=True)

    linked_repair_id = Column(
        Integer, ForeignKey("vehicle_repairs.id", ondelete="SET NULL"), nullable=True
    )
    linked_purchase_item_id = Column(
        Integer, ForeignKey("purchase_items.id", ondelete="SET NULL"), nullable=True
    )
    created_by_id = Column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    vehicle = relationship("Vehicle", foreign_keys=[vehicle_id])
    linked_repair = relationship("VehicleRepair", foreign_keys=[linked_repair_id])
    linked_purchase_item = relationship("PurchaseItem", foreign_keys=[linked_purchase_item_id])
    created_by = relationship("User", foreign_keys=[created_by_id], lazy="joined")
