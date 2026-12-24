"""Migration 0025: the owner cannot truncate the audit log; the downgrade restores 0024."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.conftest import run_alembic

INSERT = (
    "INSERT INTO audit_events (actor_label, action, target_type, target_id, changes)"
    " VALUES ('system:test', 'x.y', 'x', '1', '{}'::jsonb)"
)


def truncate(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE audit_events"))


def test_downgrade_removes_the_guard_and_upgrade_restores_it(clean_tables: Engine) -> None:
    with clean_tables.begin() as conn:
        conn.execute(text(INSERT))
    with pytest.raises(DBAPIError, match="append-only"):
        truncate(clean_tables)
    try:
        run_alembic(clean_tables, "downgrade", "0024")
        truncate(clean_tables)  # the previous schema allowed it
    finally:
        run_alembic(clean_tables, "upgrade", "head")
    with pytest.raises(DBAPIError, match="append-only"):
        truncate(clean_tables)
