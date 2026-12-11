"""Catalog administration columns (SHOP-042). Additive and reversible; no data is rewritten.

* `categories.updated_at`: optimistic-concurrency token for category edits.
* `categories.archived_at`: categories are archived, never deleted (hidden from the storefront).
* `category_attributes.required`: a product must provide the value (FR-ADM-004); existing rows
  default to optional, so no existing product becomes invalid.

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


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column("categories", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "category_attributes",
        sa.Column("required", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("category_attributes", "required")
    op.drop_column("categories", "archived_at")
    op.drop_column("categories", "updated_at")
