"""Price history: one row per change of a product price (FR-IMP-010, AC-025)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class PriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (
        CheckConstraint(
            "old_price_cents >= 0 AND new_price_cents >= 0 AND old_price_cents <> new_price_cents",
            name="change_valid",
        ),
        Index("ix_price_history_product_id_changed_at", "product_id", text("changed_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    old_price_cents: Mapped[int] = mapped_column(Integer)
    new_price_cents: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(Text)
    # Who edited the price or approved the change; NULL for automated writers (see price_changes).
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
    simulated: Mapped[bool] = mapped_column(Boolean, server_default=false())
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
