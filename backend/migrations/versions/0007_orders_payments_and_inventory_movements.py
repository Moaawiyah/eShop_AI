"""Orders, order items, status events, simulated payments and inventory movements (SHOP-037).

Additive: no existing object changes. `orders` is unique on `order_number` and on
`(user_id, idempotency_key)` (one order per submitted key); money columns carry
non-negative and consistency checks. Foreign keys are indexed; `orders (user_id,
created_at)` serves the customer's order history, newest first. `simulated_payments`
has no column for card or bank data (FR-PAY-003). `inventory_movements` is the
append-only stock ledger written by checkout (ARCHITECTURE 7.5).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

STATUSES = (
    "'pending_payment', 'paid', 'payment_failed', 'processing', 'shipped', 'delivered', "
    "'cancelled', 'refunded'"
)
revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("order_number", sa.Text(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("subtotal_cents", sa.Integer(), nullable=False),
        sa.Column("shipping_cents", sa.Integer(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=False),
        sa.Column("shipping_address", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("shipping_method", sa.Text(), nullable=False),
        sa.Column("tracking_number", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("request_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "order_number ~ '^ES-[0-9A-HJKMNP-TV-Z]{10}$'",
            name=op.f("ck_orders_order_number_format"),
        ),
        sa.CheckConstraint(
            "shipping_method IN ('standard', 'express')",
            name=op.f("ck_orders_shipping_method_allowed"),
        ),
        sa.CheckConstraint(
            f"status IN ({STATUSES})",
            name=op.f("ck_orders_status_allowed"),
        ),
        sa.CheckConstraint(
            "char_length(idempotency_key) BETWEEN 16 AND 64", name=op.f("ck_orders_key_length")
        ),
        sa.CheckConstraint(
            "char_length(request_hash) = 64", name=op.f("ck_orders_request_hash_length")
        ),
        sa.CheckConstraint("shipping_cents >= 0", name=op.f("ck_orders_shipping_non_negative")),
        sa.CheckConstraint("subtotal_cents >= 0", name=op.f("ck_orders_subtotal_non_negative")),
        sa.CheckConstraint(
            "total_cents = subtotal_cents + shipping_cents", name=op.f("ck_orders_total_consistent")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_orders_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("order_number", name=op.f("uq_orders_order_number")),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name=op.f("uq_orders_user_id_idempotency_key")
        ),
    )
    op.create_index(
        "ix_orders_user_id_created_at", "orders", ["user_id", "created_at"], unique=False
    )
    op.create_table(
        "inventory_movements",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reason IN ('sale', 'cancellation', 'adjustment')",
            name=op.f("ck_inventory_movements_reason_allowed"),
        ),
        sa.CheckConstraint("delta <> 0", name=op.f("ck_inventory_movements_delta_non_zero")),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_inventory_movements_order_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_inventory_movements_product_id_products"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_movements")),
    )
    op.create_index(
        "ix_inventory_movements_order_id", "inventory_movements", ["order_id"], unique=False
    )
    op.create_index(
        "ix_inventory_movements_product_id", "inventory_movements", ["product_id"], unique=False
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("sku", sa.Text(), nullable=False),
        sa.Column("product_name", sa.Text(), nullable=False),
        sa.Column("unit_price_cents", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("line_total_cents", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "line_total_cents = unit_price_cents * quantity",
            name=op.f("ck_order_items_line_consistent"),
        ),
        sa.CheckConstraint("quantity >= 1", name=op.f("ck_order_items_quantity_positive")),
        sa.CheckConstraint(
            "unit_price_cents >= 0", name=op.f("ck_order_items_unit_price_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_order_items_order_id_orders"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_order_items_product_id_products"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"], unique=False)
    op.create_index("ix_order_items_product_id", "order_items", ["product_id"], unique=False)
    op.create_table(
        "order_status_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"status IN ({STATUSES})",
            name=op.f("ck_order_status_events_status_allowed"),
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_order_status_events_order_id_orders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_status_events")),
    )
    op.create_index(
        "ix_order_status_events_order_id", "order_status_events", ["order_id"], unique=False
    )
    op.create_table(
        "simulated_payments",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("order_id", sa.BigInteger(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("simulator_reference", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('approved', 'declined', 'processing_error')",
            name=op.f("ck_simulated_payments_outcome_allowed"),
        ),
        sa.CheckConstraint(
            "amount_cents >= 0", name=op.f("ck_simulated_payments_amount_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_simulated_payments_order_id_orders"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulated_payments")),
    )
    op.create_index(
        "ix_simulated_payments_order_id", "simulated_payments", ["order_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_simulated_payments_order_id", table_name="simulated_payments")
    op.drop_table("simulated_payments")
    op.drop_index("ix_order_status_events_order_id", table_name="order_status_events")
    op.drop_table("order_status_events")
    op.drop_index("ix_order_items_product_id", table_name="order_items")
    op.drop_index("ix_order_items_order_id", table_name="order_items")
    op.drop_table("order_items")
    op.drop_index("ix_inventory_movements_product_id", table_name="inventory_movements")
    op.drop_index("ix_inventory_movements_order_id", table_name="inventory_movements")
    op.drop_table("inventory_movements")
    op.drop_index("ix_orders_user_id_created_at", table_name="orders")
    op.drop_table("orders")
