"""Migrations 0009 (roles) and 0010 (audit log): constraints, privileges, downgrade/upgrade."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.permissions import Role
from app.core.settings import Settings
from tests.integration.admin_support import count
from tests.integration.conftest import run_alembic
from tests.integration.database_cleanup import empty_tables
from tests.integration.test_migrations import app_role_can, current_revision, table_names


def add_user(engine: Engine, email: str) -> int:
    with engine.begin() as conn:
        return int(
            conn.execute(
                text(
                    "INSERT INTO users (email, display_name, password_hash)"
                    " VALUES (:e, 'U', repeat('x', 30)) RETURNING id"
                ),
                {"e": email},
            ).scalar_one()
        )


def test_the_role_constraint_accepts_defined_roles_and_rejects_others(
    clean_tables: Engine,
) -> None:
    user = add_user(clean_tables, "a@example.com")
    with clean_tables.begin() as conn:
        for role in Role:  # the CHECK stays in sync with the enum
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:u, :r)"),
                {"u": user, "r": role.value},
            )
    for bad in ("customer", "Administrator", "", "catalog-manager", "root"):
        with clean_tables.begin() as conn, pytest.raises(IntegrityError):
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:u, :r)"),
                {"u": user, "r": bad},
            )
    with clean_tables.begin() as conn, pytest.raises(IntegrityError):  # primary key
        conn.execute(
            text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'administrator')"),
            {"u": user},
        )


def test_role_rows_follow_their_users(clean_tables: Engine) -> None:
    granter = add_user(clean_tables, "g@example.com")
    target = add_user(clean_tables, "t@example.com")
    with clean_tables.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO user_roles (user_id, role, granted_by)"
                " VALUES (:t, 'administrator', :g)"
            ),
            {"t": target, "g": granter},
        )
        conn.execute(text("DELETE FROM users WHERE id = :g"), {"g": granter})
    assert count(clean_tables, "SELECT count(*) FROM user_roles WHERE granted_by IS NULL") == 1
    with clean_tables.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :t"), {"t": target})
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 0  # ON DELETE CASCADE


def test_a_user_with_audit_history_cannot_be_deleted(clean_tables: Engine) -> None:
    user = add_user(clean_tables, "a@example.com")
    with clean_tables.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_events (actor_id, actor_label, action, target_type, target_id,"
                " changes) VALUES (:u, 'user:1', 'x.y', 'x', '1', '{}'::jsonb)"
            ),
            {"u": user},
        )
    with clean_tables.begin() as conn, pytest.raises(IntegrityError):
        conn.execute(text("DELETE FROM users WHERE id = :u"), {"u": user})


def test_downgrade_and_upgrade_restore_the_protection(
    migrated: Engine, database_settings: Settings
) -> None:
    run_alembic(migrated, "downgrade", "0008")
    try:
        assert current_revision(migrated) == "0008"
        assert not {"user_roles", "audit_events"} & table_names(migrated)
        with migrated.connect() as conn:
            functions = conn.execute(
                text("SELECT count(*) FROM pg_proc WHERE proname = 'audit_events_reject_change'")
            ).scalar_one()
        assert functions == 0
    finally:
        run_alembic(migrated, "upgrade", "head")
    assert {"user_roles", "audit_events"} <= table_names(migrated)
    indexes = {i["name"] for i in inspect(migrated).get_indexes("audit_events")}
    assert indexes == {
        "ix_audit_events_occurred_at",
        "ix_audit_events_actor_id_occurred_at",
        "ix_audit_events_target_type_target_id",
    }
    assert app_role_can(database_settings, "SELECT count(*) FROM audit_events")
    assert app_role_can(
        database_settings,
        "INSERT INTO audit_events (actor_label, action, target_type, target_id, changes)"
        " SELECT 's', 'a', 't', '1', '{}'::jsonb WHERE false",
    )
    for statement in (
        "UPDATE audit_events SET action = action",
        "DELETE FROM audit_events WHERE false",
        "TRUNCATE audit_events",
    ):
        assert not app_role_can(database_settings, statement), statement
    with migrated.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_events (actor_label, action, target_type, target_id, changes)"
                " VALUES ('s', 'a', 't', '1', '{}'::jsonb)"
            )
        )
    with migrated.begin() as conn, pytest.raises(DBAPIError) as error:  # trigger, even for owner
        conn.execute(text("UPDATE audit_events SET action = 'b'"))
    assert "append-only" in str(error.value.orig)
    with migrated.begin() as conn, pytest.raises(DBAPIError) as error:  # the owner too
        conn.execute(text("TRUNCATE audit_events"))
    assert "append-only" in str(error.value.orig)
    empty_tables(migrated, ["audit_events"])  # only by switching the trigger off, explicitly


def test_downgrade_of_the_role_extension_refuses_while_new_roles_are_held(
    migrated: Engine,
) -> None:
    """0014 never deletes grants: it refuses, and works once the new roles are revoked."""
    user = add_user(migrated, "held@example.com")
    with migrated.begin() as conn:
        conn.execute(
            text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'order_manager')"),
            {"u": user},
        )
    try:
        run_alembic(migrated, "downgrade", "0014")  # later migrations (0015 MFA) step down first
        with pytest.raises(RuntimeError, match="Revoke those roles first"):
            run_alembic(migrated, "downgrade", "0013")
        assert current_revision(migrated) == "0014"
        assert count(migrated, "SELECT count(*) FROM user_roles") == 1  # nothing was deleted
        with migrated.begin() as conn:
            conn.execute(text("DELETE FROM user_roles"))
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'administrator')"),
                {"u": user},
            )
        run_alembic(migrated, "downgrade", "0013")
        assert current_revision(migrated) == "0013"
        with migrated.begin() as conn, pytest.raises(IntegrityError):
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:u, 'devops_operator')"),
                {"u": user},
            )
    finally:
        run_alembic(migrated, "upgrade", "head")
        with migrated.begin() as conn:
            conn.execute(text("DELETE FROM users WHERE email = 'held@example.com'"))
