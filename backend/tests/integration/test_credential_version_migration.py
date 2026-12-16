"""Migration 0022 (SHOP-057 closeout): additive credential version column, reversible."""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

from tests.integration.conftest import run_alembic


def test_downgrade_drops_the_column_and_upgrade_restores_it_with_a_zero_default(
    migrated: Engine,
) -> None:
    try:
        run_alembic(migrated, "downgrade", "0021")
        names = {column["name"] for column in inspect(migrated).get_columns("users")}
        assert "credential_version" not in names
        assert {"password_hash", "password_changed_at"} <= names
    finally:
        run_alembic(migrated, "upgrade", "head")
    column = next(
        c for c in inspect(migrated).get_columns("users") if c["name"] == "credential_version"
    )
    assert column["nullable"] is False
    with migrated.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash) "
                "VALUES ('mig@example.com', 'Mig', repeat('x', 30))"
            )
        )
        stored = conn.execute(
            text("SELECT credential_version FROM users WHERE email = 'mig@example.com'")
        ).scalar_one()
        conn.execute(text("DELETE FROM users WHERE email = 'mig@example.com'"))
    assert stored == 0
