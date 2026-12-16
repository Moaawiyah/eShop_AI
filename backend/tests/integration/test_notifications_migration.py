"""Migration 0017 (SHOP-057): tables, constraints, role privileges and reversibility."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.settings import Settings
from app.database.urls import application_url, connect_args
from tests.integration.conftest import run_alembic

TABLES = {"notifications", "password_reset_tokens"}
USER = (
    "INSERT INTO users (email, display_name, password_hash) VALUES ('m@example.test', 'M', '"
    + "h" * 40
    + "')"
)
NOTIFICATION = (
    "INSERT INTO notifications (user_id, channel, template, status, data, idempotency_key)"
    " SELECT id, :channel, 't', :status, '{}', :key FROM users"
)


def test_downgrade_removes_only_these_tables_and_upgrade_restores_them(migrated: Engine) -> None:
    try:
        run_alembic(migrated, "downgrade", "0016")
        existing = set(inspect(migrated).get_table_names())
        assert not TABLES & existing
        assert {"users", "jobs"} <= existing
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert set(inspect(migrated).get_table_names()) >= TABLES


def test_constraints_reject_bad_values_and_duplicate_keys(clean_tables: Engine) -> None:
    with clean_tables.begin() as conn:
        conn.execute(text(USER))
    for params in (
        {"channel": "sms", "status": "sent", "key": None},
        {"channel": "email", "status": "weird", "key": None},
    ):
        with pytest.raises(IntegrityError), clean_tables.begin() as conn:
            conn.execute(text(NOTIFICATION), params)
    with clean_tables.begin() as conn:
        conn.execute(text(NOTIFICATION), {"channel": "email", "status": "sent", "key": None})
        conn.execute(text(NOTIFICATION), {"channel": "email", "status": "sent", "key": None})
        conn.execute(text(NOTIFICATION), {"channel": "email", "status": "sent", "key": "k"})
    with pytest.raises(IntegrityError), clean_tables.begin() as conn:
        conn.execute(text(NOTIFICATION), {"channel": "email", "status": "sent", "key": "k"})


def test_token_hashes_are_unique_and_users_cascade(clean_tables: Engine) -> None:
    insert = (
        "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)"
        " SELECT id, :h, now() FROM users"
    )
    with clean_tables.begin() as conn:
        conn.execute(text(USER))
        conn.execute(text(insert), {"h": "a" * 64})
    with pytest.raises(IntegrityError), clean_tables.begin() as conn:
        conn.execute(text(insert), {"h": "a" * 64})
    with clean_tables.begin() as conn:
        conn.execute(text(NOTIFICATION), {"channel": "in_app", "status": "delivered", "key": None})
        conn.execute(text("DELETE FROM users"))
        assert conn.execute(text("SELECT count(*) FROM password_reset_tokens")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM notifications")).scalar_one() == 0


def test_the_application_role_can_use_but_not_alter_the_tables(
    clean_tables: Engine, database_settings: Settings
) -> None:
    engine = create_engine(
        application_url(database_settings), connect_args=connect_args(database_settings)
    )
    try:
        with engine.begin() as conn:
            for table in TABLES:
                conn.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - fixed names
        with pytest.raises(ProgrammingError), engine.begin() as conn:
            conn.execute(text("ALTER TABLE notifications ADD COLUMN x int"))
    finally:
        engine.dispose()
