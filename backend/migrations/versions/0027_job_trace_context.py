"""Trace context of the request that enqueued a job (SHOP-088, ADR-0028). Additive.

`jobs.trace_context` holds a W3C `traceparent` (random trace and span IDs and one flag, no data
about a person) while tracing is on, so that the trace of the job continues that of the request.
A nullable column without a default does not rewrite the table. The previous release ignores it.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("trace_context", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "trace_context")
