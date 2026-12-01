"""Product keyword search (SHOP-027, ADR-0011).

Adds the `pg_trgm` extension (a trusted extension: the schema-owning
migration role may create it), the generated `products.search_vector`
column and two GIN indexes:

- `ix_products_search_vector` serves prefix full-text matching and ranking
  (`search_vector @@ to_tsquery(...)`, `ts_rank`).
- `ix_products_search_text_trgm` serves typo-tolerant matching with the
  trigram word-similarity operator (`:query <% search_text`).

Expand-only change: existing queries keep working without the new column.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.add_column(
        "products",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english'::regconfig, search_text)", persisted=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_products_search_vector", "products", ["search_vector"], postgresql_using="gin"
    )
    op.create_index(
        "ix_products_search_text_trgm",
        "products",
        ["search_text"],
        postgresql_using="gin",
        postgresql_ops={"search_text": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_products_search_text_trgm", table_name="products")
    op.drop_index("ix_products_search_vector", table_name="products")
    op.drop_column("products", "search_vector")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
