"""Stock levels (ARCHITECTURE 7.1 and 7.5). Private to the inventory module.

The movement ledger and stock adjustments arrive with checkout and the
back office (M3, M4).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.inventory.domain import DEFAULT_LOW_STOCK_THRESHOLD


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("on_hand >= 0", name="on_hand_non_negative"),
        CheckConstraint("low_stock_threshold >= 0", name="threshold_non_negative"),
    )

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), primary_key=True
    )
    on_hand: Mapped[int] = mapped_column(Integer)
    low_stock_threshold: Mapped[int] = mapped_column(
        Integer, server_default=str(DEFAULT_LOW_STOCK_THRESHOLD)
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
