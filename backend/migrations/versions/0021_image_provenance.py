"""Remote image provenance on `product_images` (SHOP-062, ADR-0018). Additive only.

`fetched_at`, `sha256` (of the stored, re-encoded bytes) and `source_url_hash` (sha256 of the
source URL) are NULL for demo and referenced images. A partial unique index on
`(product_id, source_url_hash)` makes ingestion idempotent per product and source URL.
`licence`, `attribution` and `source_url` already exist on the table.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "uq_product_images_product_id_source_url_hash"


def upgrade() -> None:
    op.add_column("product_images", sa.Column("fetched_at", sa.DateTime(timezone=True)))
    op.add_column("product_images", sa.Column("sha256", sa.Text()))
    op.add_column("product_images", sa.Column("source_url_hash", sa.Text()))
    op.create_check_constraint(
        "hashes_are_sha256",
        "product_images",
        "(sha256 IS NULL OR sha256 ~ '^[0-9a-f]{64}$')"
        " AND (source_url_hash IS NULL OR source_url_hash ~ '^[0-9a-f]{64}$')",
    )
    op.create_index(
        INDEX,
        "product_images",
        ["product_id", "source_url_hash"],
        unique=True,
        postgresql_where=sa.text("source_url_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(INDEX, table_name="product_images")
    op.drop_constraint(op.f("ck_product_images_hashes_are_sha256"), "product_images", type_="check")
    op.drop_column("product_images", "source_url_hash")
    op.drop_column("product_images", "sha256")
    op.drop_column("product_images", "fetched_at")
