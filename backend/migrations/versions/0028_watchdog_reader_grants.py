"""Column grants for the read-only role of the Watchdog (SHOP-090, ADR-0028). Expand-only.

When the role named by `WATCHDOG_POSTGRES_USER` (default `eshop_watchdog`) exists, it receives
SELECT on the few columns it counts: states and times. No payload, error text, actor, worker name
or any other table. Roles are created outside migrations
(`deployment/docker/postgres/sql/watchdog_role.sql`); without the role this migration changes
nothing. To grant a role created later, run `alembic downgrade 0027 && alembic upgrade head` once
(it only revokes and grants these columns).

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-27
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

from app.core.settings import Settings

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = {
    "jobs": "id, status, attempts, run_at, locked_until, started_at, finished_at,"
    " dead_lettered_at, discarded_at",
    "job_schedule_slots": "schedule_name, slot_start",
    "worker_heartbeats": "started_at, last_beat_at, state",
}


def _for_the_role(action: str) -> None:
    """Run `action` (with %I for the role name) for each table when the role exists."""
    # A fresh Settings, not the cached `get_settings()`: a migration must not fill that cache.
    role = Settings().watchdog_postgres_user.replace("'", "''")
    for table, columns in COLUMNS.items():
        statement = action.format(columns=columns, table=table)
        op.execute(
            f"""
            DO $$
            BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
                EXECUTE format('{statement}', '{role}');
              END IF;
            END $$;
            """  # noqa: S608 (validated role-name setting and constant names)
        )


def upgrade() -> None:
    _for_the_role("GRANT SELECT ({columns}) ON {table} TO %I")


def downgrade() -> None:
    _for_the_role("REVOKE SELECT ({columns}) ON {table} FROM %I")
