"""Price synchronization tables (SHOP-059). Private to the imports module."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base

APPROVAL_STATUSES = "'pending','approved','rejected','superseded'"


class PriceSyncRun(Base):
    """One completed synchronization of one slot; the unique slot makes a rerun a no-op."""

    __tablename__ = "price_sync_runs"
    __table_args__ = (
        UniqueConstraint("slot_start"),
        CheckConstraint("trigger IN ('scheduled','manual')", name="trigger_valid"),
        Index("ix_price_sync_runs_created_at", text("created_at DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    slot_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    trigger: Mapped[str] = mapped_column(Text)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(Text)
    simulated: Mapped[bool] = mapped_column(Boolean, server_default=false())
    threshold_percent: Mapped[int] = mapped_column(Integer)
    examined_count: Mapped[int] = mapped_column(Integer, server_default="0")
    applied_count: Mapped[int] = mapped_column(Integer, server_default="0")
    held_count: Mapped[int] = mapped_column(Integer, server_default="0")
    unchanged_count: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PriceChangeApproval(Base):
    __tablename__ = "price_change_approvals"
    __table_args__ = (
        CheckConstraint(f"status IN ({APPROVAL_STATUSES})", name="status_valid"),
        CheckConstraint(
            "old_cents >= 0 AND proposed_cents >= 0 AND old_cents <> proposed_cents",
            name="change_valid",
        ),
        Index(
            "uq_price_change_approvals_pending_product",
            "product_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_price_change_approvals_status_created_at", "status", text("created_at DESC")),
        Index("ix_price_change_approvals_product_id", "product_id"),
        Index("ix_price_change_approvals_run_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("price_sync_runs.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    old_cents: Mapped[int] = mapped_column(Integer)
    proposed_cents: Mapped[int] = mapped_column(Integer)
    change_pct: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    source: Mapped[str] = mapped_column(Text)
    simulated: Mapped[bool] = mapped_column(Boolean, server_default=false())
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
