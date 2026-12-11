"""Indexes for back-office order search (SHOP-044). Additive: no existing object changes.

`orders (status, created_at)` serves the status filter with newest-first ordering,
`orders (created_at)` the date range without a status, and a `text_pattern_ops` index makes
order-number PREFIX search indexable under any collation.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_orders_status_created_at", "orders", ["status", "created_at"])
    op.create_index("ix_orders_created_at", "orders", ["created_at"])
    op.create_index(
        "ix_orders_order_number_pattern",
        "orders",
        ["order_number"],
        postgresql_ops={"order_number": "text_pattern_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_orders_order_number_pattern", table_name="orders")
    op.drop_index("ix_orders_created_at", table_name="orders")
    op.drop_index("ix_orders_status_created_at", table_name="orders")
