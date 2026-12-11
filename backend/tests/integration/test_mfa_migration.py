"""Migration 0015 (SHOP-047, TOTP MFA tables): downgrade, upgrade and cascade behaviour."""

from __future__ import annotations

from sqlalchemy import Engine, inspect, text

from tests.integration.conftest import run_alembic
from tests.integration.test_migrations import current_revision

TABLES = {"user_mfa", "mfa_recovery_codes"}


def test_downgrade_removes_only_the_mfa_tables_and_upgrade_restores_them(
    migrated: Engine,
) -> None:
    run_alembic(migrated, "downgrade", "0014")
    try:
        assert current_revision(migrated) == "0014"
        existing = set(inspect(migrated).get_table_names())
        assert not (TABLES & existing)
        assert {"users", "audit_events", "user_roles"} <= existing  # nothing else touched
    finally:
        run_alembic(migrated, "upgrade", "head")
    inspector = inspect(migrated)
    assert set(inspector.get_table_names()) >= TABLES
    assert {c["name"] for c in inspector.get_columns("user_mfa")} == {
        "user_id",
        "secret_encrypted",
        "confirmed_at",
        "last_used_step",
        "created_at",
    }
    uniques = {u["name"] for u in inspector.get_unique_constraints("mfa_recovery_codes")}
    assert "uq_mfa_recovery_user_hash" in uniques


def test_mfa_rows_disappear_with_their_user(migrated: Engine) -> None:
    with migrated.begin() as conn:
        user_id = conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash) "
                "VALUES ('mfa-migration@example.com', 'M', :hash) RETURNING id"
            ),
            {"hash": "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"},
        ).scalar_one()
        conn.execute(
            text("INSERT INTO user_mfa (user_id, secret_encrypted) VALUES (:u, 'ciphertext')"),
            {"u": user_id},
        )
        conn.execute(
            text("INSERT INTO mfa_recovery_codes (user_id, code_hash) VALUES (:u, 'hash')"),
            {"u": user_id},
        )
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
        assert conn.execute(text("SELECT count(*) FROM user_mfa")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM mfa_recovery_codes")).scalar_one() == 0
