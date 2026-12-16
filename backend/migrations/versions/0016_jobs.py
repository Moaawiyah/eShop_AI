"""Background jobs, attempt history and schedule slots (SHOP-052, ADR-0016). Additive.

`jobs` (state, lease, retry linkage, optional idempotency key, dead-letter and discard
timestamps), `job_attempts` (one row per execution) and `job_schedule_slots` (the unique
`(schedule_name, slot_start)` row that makes a schedule fire once). The application role
(also used by the worker) gets SELECT, INSERT, UPDATE and DELETE through the default
privileges set up by `database.sql`; no extra grant is needed or made.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'queued','running','succeeded','partially_succeeded','failed','cancelled'"
OUTCOMES = (
    "'running','succeeded','partially_succeeded','transient_error','permanent_error',"
    "'lease_expired'"
)


def _timestamp(name: str, *, default: bool = False, nullable: bool = True) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.func.now() if default else None,
        nullable=nullable and not default,
    )


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_by", sa.Text(), nullable=True),
        _timestamp("locked_until"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("actor_id", sa.BigInteger(), nullable=True),
        sa.Column("correlation_id", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("retry_of", sa.BigInteger(), nullable=True),
        _timestamp("created_at", default=True),
        _timestamp("started_at"),
        _timestamp("finished_at"),
        _timestamp("dead_lettered_at"),
        _timestamp("discarded_at"),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_jobs_status_valid")),
        sa.CheckConstraint(
            "attempts >= 0 AND max_attempts >= 1", name=op.f("ck_jobs_attempts_valid")
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name=op.f("fk_jobs_actor_id_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["retry_of"], ["jobs.id"], name=op.f("fk_jobs_retry_of_jobs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "uq_jobs_idempotency_key",
        "jobs",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index("ix_jobs_status_run_at", "jobs", ["status", "run_at"])
    op.create_index(
        "ix_jobs_dead_lettered_at",
        "jobs",
        ["dead_lettered_at"],
        postgresql_where=sa.text("dead_lettered_at IS NOT NULL"),
    )
    op.create_index("ix_jobs_job_type_created_at", "jobs", ["job_type", "created_at"])
    op.create_index("ix_jobs_retry_of", "jobs", ["retry_of"])

    op.create_table(
        "job_attempts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=False),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        _timestamp("finished_at"),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(f"outcome IN ({OUTCOMES})", name=op.f("ck_job_attempts_outcome_valid")),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_attempts_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_attempts")),
        sa.UniqueConstraint(
            "job_id", "attempt_number", name="uq_job_attempts_job_id_attempt_number"
        ),
    )

    op.create_table(
        "job_schedule_slots",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("schedule_name", sa.Text(), nullable=False),
        sa.Column("slot_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("job_id", sa.BigInteger(), nullable=True),
        _timestamp("created_at", default=True),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_job_schedule_slots_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_schedule_slots")),
        sa.UniqueConstraint(
            "schedule_name",
            "slot_start",
            name="uq_job_schedule_slots_schedule_name_slot_start",
        ),
    )


def downgrade() -> None:
    op.drop_table("job_schedule_slots")
    op.drop_table("job_attempts")
    for index in (
        "ix_jobs_retry_of",
        "ix_jobs_job_type_created_at",
        "ix_jobs_dead_lettered_at",
        "ix_jobs_status_run_at",
        "uq_jobs_idempotency_key",
    ):
        op.drop_index(index, table_name="jobs")
    op.drop_table("jobs")
