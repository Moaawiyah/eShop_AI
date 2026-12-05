"""Stock levels and the movement ledger (ARCHITECTURE 7.1 and 7.5). Private to the module.

Every change of `on_hand` made for an order writes a movement (SHOP-037); back-office
adjustments arrive in M4. `inventory_movements.order_id` references the orders table
at the schema level only: this module never imports the orders module.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    func,
)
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


class InventoryMovement(Base):
    """Append-only ledger: `delta` is negative for a sale, positive for a restock."""

    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint("delta <> 0", name="delta_non_zero"),
        CheckConstraint("reason IN ('sale', 'cancellation', 'adjustment')", name="reason_allowed"),
        Index("ix_inventory_movements_product_id", "product_id"),
        Index("ix_inventory_movements_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
