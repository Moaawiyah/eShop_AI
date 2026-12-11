"""Orders, order items and status events (ARCHITECTURE 7). Private to the orders module.

Order items copy sku, name and unit price at purchase time and the order copies the shipping
address, so later catalog changes never alter past orders (ARCHITECTURE 7.6). Money is
integer USD cents with non-negative checks (ADR-0005).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.modules.orders.domain import ORDER_NUMBER_PATTERN

STATUSES = (
    "pending_payment",
    "paid",
    "payment_failed",
    "processing",
    "shipped",
    "delivered",
    "cancelled",
    "refunded",
)
STATUS_LIST = ", ".join(f"'{status}'" for status in STATUSES)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUS_LIST})", name="status_allowed"),
        CheckConstraint(
            "shipping_method IN ('standard', 'express')", name="shipping_method_allowed"
        ),
        CheckConstraint("subtotal_cents >= 0", name="subtotal_non_negative"),
        CheckConstraint("shipping_cents >= 0", name="shipping_non_negative"),
        CheckConstraint("total_cents = subtotal_cents + shipping_cents", name="total_consistent"),
        CheckConstraint(f"order_number ~ '{ORDER_NUMBER_PATTERN}'", name="order_number_format"),
        CheckConstraint("char_length(idempotency_key) BETWEEN 16 AND 64", name="key_length"),
        CheckConstraint("char_length(request_hash) = 64", name="request_hash_length"),
        UniqueConstraint("user_id", "idempotency_key"),
        # Order history of a customer, newest first (FR-ORD-004).
        Index("ix_orders_user_id_created_at", "user_id", "created_at"),
        # Back-office search (SHOP-044): status filter, date range, order-number prefix.
        Index("ix_orders_status_created_at", "status", "created_at"),
        Index("ix_orders_created_at", "created_at"),
        Index(
            "ix_orders_order_number_pattern",
            "order_number",
            postgresql_ops={"order_number": "text_pattern_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_number: Mapped[str] = mapped_column(Text, unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(Text)
    subtotal_cents: Mapped[int] = mapped_column(Integer)
    shipping_cents: Mapped[int] = mapped_column(Integer)
    total_cents: Mapped[int] = mapped_column(Integer)
    shipping_address: Mapped[dict[str, Any]] = mapped_column(JSONB)
    shipping_method: Mapped[str] = mapped_column(Text)
    tracking_number: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="quantity_positive"),
        CheckConstraint("unit_price_cents >= 0", name="unit_price_non_negative"),
        CheckConstraint("line_total_cents = unit_price_cents * quantity", name="line_consistent"),
        Index("ix_order_items_order_id", "order_id"),
        Index("ix_order_items_product_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    sku: Mapped[str] = mapped_column(Text)
    product_name: Mapped[str] = mapped_column(Text)
    unit_price_cents: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
    line_total_cents: Mapped[int] = mapped_column(Integer)


class OrderStatusEvent(Base):
    __tablename__ = "order_status_events"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUS_LIST})", name="status_allowed"),
        Index("ix_order_status_events_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
