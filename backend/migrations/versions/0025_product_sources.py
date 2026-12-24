"""Sources of real product data (SHOP-128, ADR-0029, FR-IMP-026/027). Additive only.

All columns are nullable: the synthetic catalog and every existing row leave them empty.

* `products.source_name`, `source_url`, `verified_on`: where the product's identity comes from.
* `product_specs.source_url`: the page a specification value was verified against.
* `product_images.source_page_url`: the page that states a photograph's author and licence
  (`source_url` stays the file that was downloaded).
* `products.photograph_ref`: the photograph the latest verified import wants, so a job that was
  queued before a withdrawal stores nothing.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-22
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HTTPS = "{column} IS NULL OR {column} LIKE 'https://%'"
COLUMNS = (
    ("products", "source_url"),
    ("product_specs", "source_url"),
    ("product_images", "source_page_url"),
)


def upgrade() -> None:
    op.add_column("products", sa.Column("source_name", sa.Text(), nullable=True))
    op.add_column("products", sa.Column("verified_on", sa.Date(), nullable=True))
    op.add_column("products", sa.Column("photograph_ref", sa.Text(), nullable=True))
    for table, column in COLUMNS:
        op.add_column(table, sa.Column(column, sa.Text(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{table}_{column}_https"), table, HTTPS.format(column=column)
        )


def downgrade() -> None:
    for table, column in reversed(COLUMNS):
        op.drop_constraint(op.f(f"ck_{table}_{column}_https"), table, type_="check")
        op.drop_column(table, column)
    op.drop_column("products", "photograph_ref")
    op.drop_column("products", "verified_on")
    op.drop_column("products", "source_name")
