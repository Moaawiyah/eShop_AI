"""Sign of life of each worker process (SHOP-086, ADR-0027). Additive.

`worker_heartbeats` has one row per worker process: when it started, when its job loop last
reported and whether it is idle, busy or was stopped cleanly. Readers in other containers (the
Watchdog, ADR-0028) use it because they cannot see the worker's heartbeat files. It
holds no customer data; `worker_id` contains the host name, like `jobs.locked_by`.

The application role gets SELECT, INSERT, UPDATE and DELETE through the default privileges set up
by `database.sql`, like the job tables (0016). The previous release does not use the table.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_beat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("state_since", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('idle','busy','stopped')", name=op.f("ck_worker_heartbeats_state_valid")
        ),
        sa.PrimaryKeyConstraint("worker_id", name=op.f("pk_worker_heartbeats")),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeats")
