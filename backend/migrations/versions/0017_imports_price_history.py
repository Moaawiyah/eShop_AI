"""Product import and price history tables (SHOP-055). Additive only.

`import_files` holds an uploaded file between dry run and confirmation (bounded by the upload
limit; unconfirmed files are purged). `import_jobs` links a confirmed import to its
`jobs` row with counts and the retry link; `import_job_errors` keeps the per-row problems;
`price_history` records every change of a product price (FR-IMP-010). The application role
(also used by the worker) gets its privileges from the default privileges of `database.sql`.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'queued','running','succeeded','partially_succeeded','failed','cancelled'"


def _now(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.func.now(),
        nullable=nullable,
    )


def _count(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade() -> None:
    op.create_table(
        "import_files",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("file_format", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_by", sa.BigInteger(), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _now("created_at"),
        sa.CheckConstraint("file_format IN ('csv','json')", name=op.f("ck_import_files_format")),
        sa.ForeignKeyConstraint(
            ["uploaded_by"], ["users.id"], name=op.f("fk_import_files_uploaded_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_files")),
    )
    op.create_index("ix_import_files_created_at", "import_files", ["created_at"])
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=False),
        sa.Column("file_id", sa.BigInteger(), nullable=False),
        sa.Column("requested_by", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("total_rows", sa.Integer(), nullable=True),
        _count("created_count"),
        _count("updated_count"),
        _count("skipped_count"),
        _count("failed_count"),
        sa.Column("retry_of", sa.BigInteger(), nullable=True),
        _now("created_at"),
        _now("started_at", nullable=True),
        _now("finished_at", nullable=True),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_import_jobs_status_valid")),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], name=op.f("fk_import_jobs_job_id_jobs")),
        sa.ForeignKeyConstraint(
            ["file_id"], ["import_files.id"], name=op.f("fk_import_jobs_file_id_import_files")
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name=op.f("fk_import_jobs_requested_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["retry_of"], ["import_jobs.id"], name=op.f("fk_import_jobs_retry_of_import_jobs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_jobs")),
        sa.UniqueConstraint("job_id", name=op.f("uq_import_jobs_job_id")),
    )
    op.create_index("ix_import_jobs_status_created_at", "import_jobs", ["status", "created_at"])
    op.create_index(
        "uq_import_jobs_file_id_original",
        "import_jobs",
        ["file_id"],
        unique=True,
        postgresql_where=sa.text("retry_of IS NULL"),
    )
    op.create_index("ix_import_jobs_retry_of", "import_jobs", ["retry_of"])
    op.create_table(
        "import_job_errors",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("import_job_id", sa.BigInteger(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind IN ('invalid','duplicate','conflict')", name=op.f("ck_import_job_errors_kind")
        ),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name=op.f("fk_import_job_errors_import_job_id_import_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_job_errors")),
    )
    op.create_index(
        "ix_import_job_errors_import_job_id_row_number",
        "import_job_errors",
        ["import_job_id", "row_number"],
    )
    op.create_table(
        "price_history",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("old_price_cents", sa.Integer(), nullable=False),
        sa.Column("new_price_cents", sa.Integer(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("simulated", sa.Boolean(), server_default=sa.false(), nullable=False),
        _now("changed_at"),
        sa.CheckConstraint(
            "old_price_cents >= 0 AND new_price_cents >= 0 AND old_price_cents <> new_price_cents",
            name=op.f("ck_price_history_change_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_price_history_product_id_products"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_price_history")),
    )
    op.create_index(
        "ix_price_history_product_id_changed_at",
        "price_history",
        ["product_id", sa.text("changed_at DESC")],
    )


def downgrade() -> None:
    op.drop_table("price_history")
    op.drop_table("import_job_errors")
    op.drop_table("import_jobs")
    op.drop_table("import_files")
