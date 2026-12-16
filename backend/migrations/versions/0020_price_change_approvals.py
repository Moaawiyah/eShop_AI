"""Price synchronization runs and change approvals (SHOP-059). Additive only.

`price_sync_runs` records each completed synchronization of one slot (unique slot: a rerun is
a no-op). `price_change_approvals` holds a change above the threshold until an administrator
or catalog manager approves or rejects it; at most one is pending per product.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _count(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade() -> None:
    op.create_table(
        "price_sync_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("slot_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        sa.Column("requested_by", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("simulated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("threshold_percent", sa.Integer(), nullable=False),
        _count("examined_count"),
        _count("applied_count"),
        _count("held_count"),
        _count("unchanged_count"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "trigger IN ('scheduled','manual')", name=op.f("ck_price_sync_runs_trigger_valid")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_price_sync_runs_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_price_sync_runs_requested_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_sync_runs")),
        sa.UniqueConstraint("slot_start", name=op.f("uq_price_sync_runs_slot_start")),
    )
    op.create_index(
        "ix_price_sync_runs_created_at", "price_sync_runs", [sa.text("created_at DESC")]
    )
    op.create_table(
        "price_change_approvals",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("old_cents", sa.Integer(), nullable=False),
        sa.Column("proposed_cents", sa.Integer(), nullable=False),
        sa.Column("change_pct", sa.Numeric(8, 2), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("simulated", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','superseded')",
            name=op.f("ck_price_change_approvals_status_valid"),
        ),
        sa.CheckConstraint(
            "old_cents >= 0 AND proposed_cents >= 0 AND old_cents <> proposed_cents",
            name=op.f("ck_price_change_approvals_change_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["price_sync_runs.id"],
            name=op.f("fk_price_change_approvals_run_id_price_sync_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_price_change_approvals_product_id_products"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_price_change_approvals_decided_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_change_approvals")),
    )
    op.create_index(
        "uq_price_change_approvals_pending_product",
        "price_change_approvals",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_price_change_approvals_status_created_at",
        "price_change_approvals",
        ["status", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_price_change_approvals_product_id", "price_change_approvals", ["product_id"]
    )
    op.create_index("ix_price_change_approvals_run_id", "price_change_approvals", ["run_id"])


def downgrade() -> None:
    op.drop_table("price_change_approvals")
    op.drop_table("price_sync_runs")
