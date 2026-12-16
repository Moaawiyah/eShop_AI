"""Probable duplicate review queue for imports (SHOP-061). Additive only.

`import_duplicate_candidates` holds one imported row that looks like an existing product (similar
normalised title, FR-IMP-009) until a person decides: `confirmed_duplicate` keeps the row
skipped, `not_duplicate` releases it for a failed-record retry (FR-IMP-017). Nothing is merged.
The row and the candidate are kept as small snapshots so the review needs no catalog read.
`retry_job_id` marks a released row that a retry has taken over.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "import_duplicate_candidates",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("import_job_id", sa.BigInteger(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("incoming_external_id", sa.Text(), nullable=False),
        sa.Column("incoming_name", sa.Text(), nullable=False),
        sa.Column("incoming_brand", sa.Text(), nullable=False),
        sa.Column("incoming_price_cents", sa.Integer(), nullable=False),
        sa.Column("candidate_product_id", sa.BigInteger(), nullable=False),
        sa.Column("candidate_sku", sa.Text(), nullable=False),
        sa.Column("candidate_name", sa.Text(), nullable=False),
        sa.Column("candidate_price_cents", sa.Integer(), nullable=False),
        sa.Column("score", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("retry_job_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending','confirmed_duplicate','not_duplicate')",
            name=op.f("ck_import_duplicate_candidates_status"),
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 1 AND incoming_price_cents >= 0"
            " AND candidate_price_cents >= 0",
            name=op.f("ck_import_duplicate_candidates_values"),
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (decided_at IS NULL AND decided_by IS NULL)",
            name=op.f("ck_import_duplicate_candidates_decided"),
        ),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_import_duplicate_candidates_import_job_id_import_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_product_id"],
            ["products.id"],
            name=op.f("fk_import_duplicate_candidates_candidate_product_id_products"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_import_duplicate_candidates_decided_by_users"),
        ),
        sa.ForeignKeyConstraint(
            ["retry_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_import_duplicate_candidates_retry_job_id_import_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_duplicate_candidates")),
        sa.UniqueConstraint(
            "import_job_id",
            "row_number",
            name=op.f("uq_import_duplicate_candidates_import_job_id_row_number"),
        ),
    )
    op.create_index(
        "ix_import_duplicate_candidates_job_status",
        "import_duplicate_candidates",
        ["import_job_id", "status", "row_number"],
    )


def downgrade() -> None:
    op.drop_table("import_duplicate_candidates")
