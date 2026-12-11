"""Back-office stock adjustments (SHOP-043). Additive: existing rows and writers stay valid.

`inventory_movements` gains `adjustment_reason`, `note` and `actor_id` (FK users). Constraints
tie them to the movement kind: an `adjustment` row must carry an allowed reason code and its
actor; every other kind (`sale`, `cancellation`) must carry none of the three. Indexes serve
the global newest-first history and the actor foreign key.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = "'received', 'returned', 'damaged', 'lost', 'correction'"
TABLE = "inventory_movements"
CONSTRAINTS = {
    "adjustment_reason_allowed": f"adjustment_reason IS NULL OR adjustment_reason IN ({REASONS})",
    "adjustment_requires_reason": (
        "reason <> 'adjustment' OR (adjustment_reason IS NOT NULL AND actor_id IS NOT NULL)"
    ),
    "adjustment_fields_only": (
        "reason = 'adjustment' OR (adjustment_reason IS NULL AND note IS NULL AND actor_id IS NULL)"
    ),
    "note_length": "note IS NULL OR char_length(note) <= 500",
}


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("adjustment_reason", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("note", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("actor_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_inventory_movements_actor_id_users"),
        TABLE,
        "users",
        ["actor_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    for name, expression in CONSTRAINTS.items():
        op.create_check_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, expression)
    op.create_index("ix_inventory_movements_actor_id", TABLE, ["actor_id"])
    op.create_index("ix_inventory_movements_created_at", TABLE, ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_inventory_movements_created_at", table_name=TABLE)
    op.drop_index("ix_inventory_movements_actor_id", table_name=TABLE)
    for name in CONSTRAINTS:
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check")
    op.drop_constraint("fk_inventory_movements_actor_id_users", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "actor_id")
    op.drop_column(TABLE, "note")
    op.drop_column(TABLE, "adjustment_reason")
