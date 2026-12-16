"""Migration 0016 (SHOP-052): tables, constraints, application-role grants and reversibility."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.settings import Settings
from app.database.urls import application_url, connect_args
from tests.integration.conftest import run_alembic

TABLES = {"jobs", "job_attempts", "job_schedule_slots"}
INSERT_JOB = (
    "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at, idempotency_key)"
    " VALUES ('t', '{}', :status, 0, 5, now(), :key)"
)


def test_downgrade_removes_only_the_job_tables_and_upgrade_restores_them(migrated: Engine) -> None:
    try:
        run_alembic(migrated, "downgrade", "0015")
        existing = set(inspect(migrated).get_table_names())
        assert not TABLES & existing
        assert {"users", "user_mfa", "audit_events"} <= existing
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert set(inspect(migrated).get_table_names()) >= TABLES


def test_constraints_reject_bad_states_and_duplicate_keys(migrated: Engine) -> None:
    with migrated.begin() as conn:
        conn.execute(text("TRUNCATE jobs RESTART IDENTITY CASCADE"))
    with pytest.raises(IntegrityError), migrated.begin() as conn:
        conn.execute(text(INSERT_JOB), {"status": "paused", "key": None})
    with migrated.begin() as conn:  # several jobs without a key are fine
        conn.execute(text(INSERT_JOB), {"status": "queued", "key": None})
        conn.execute(text(INSERT_JOB), {"status": "queued", "key": None})
        conn.execute(text(INSERT_JOB), {"status": "queued", "key": "k"})
    with pytest.raises(IntegrityError), migrated.begin() as conn:
        conn.execute(text(INSERT_JOB), {"status": "queued", "key": "k"})
    with migrated.begin() as conn:
        conn.execute(text("TRUNCATE jobs RESTART IDENTITY CASCADE"))


def test_the_application_role_can_work_the_queue_but_not_alter_the_schema(
    migrated: Engine, database_settings: Settings
) -> None:
    engine = create_engine(
        application_url(database_settings), connect_args=connect_args(database_settings)
    )
    try:
        with engine.begin() as conn:
            for table in TABLES:
                conn.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - fixed names
            conn.execute(text(INSERT_JOB), {"status": "queued", "key": "role-check"})
            conn.execute(
                text("UPDATE jobs SET status = 'running' WHERE idempotency_key = 'role-check'")
            )
            conn.execute(text("DELETE FROM jobs WHERE idempotency_key = 'role-check'"))
        with pytest.raises(Exception, match="must be owner"), engine.begin() as conn:
            conn.execute(text("DROP TABLE jobs"))
    finally:
        engine.dispose()
