"""Actor of a price change on `price_history` (SHOP-055, FR-IMP-010, AC-025). Additive only.

`actor_user_id` is the back-office user who edited the price or approved the change. It is NULL
for automated writers (file import, scheduled price sync, demo seed) and for every row written
before this revision. Like `audit_events.actor_id`, the reference keeps the user row.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-19
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONSTRAINT = "fk_price_history_actor_user_id_users"


def upgrade() -> None:
    op.add_column("price_history", sa.Column("actor_user_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(CONSTRAINT, "price_history", "users", ["actor_user_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(CONSTRAINT, "price_history", type_="foreignkey")
    op.drop_column("price_history", "actor_user_id")
