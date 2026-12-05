"""Simulated payment attempts (FR-PAY-005, ARCHITECTURE 7.7). Private to the payments module.

Deliberately no column for card numbers, CVV or bank details (FR-PAY-003).
`order_id` references the orders table at the schema level only.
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


class SimulatedPayment(Base):
    __tablename__ = "simulated_payments"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('approved', 'declined', 'processing_error')", name="outcome_allowed"
        ),
        CheckConstraint("amount_cents >= 0", name="amount_non_negative"),
        Index("ix_simulated_payments_order_id", "order_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"))
    outcome: Mapped[str] = mapped_column(Text)
    amount_cents: Mapped[int] = mapped_column(Integer)
    simulator_reference: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
