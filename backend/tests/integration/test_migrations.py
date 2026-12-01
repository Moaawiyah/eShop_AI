"""Alembic migrations against real PostgreSQL (SHOP-023, ADR-0011)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import ProgrammingError

from app.core.settings import Settings
from app.database.base import Base
from app.database.urls import application_url
from tests.integration.conftest import ALEMBIC_INI, run_alembic


def table_names(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as conn:
        return MigrationContext.configure(conn).get_current_revision()


def test_single_head_and_linear_history() -> None:
    script = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
    assert len(script.get_heads()) == 1
    for revision in script.walk_revisions():
        assert revision.down_revision is None or isinstance(revision.down_revision, str)


def test_upgrade_downgrade_upgrade_on_empty_database(migrated: Engine) -> None:
    head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    assert current_revision(migrated) == head
    run_alembic(migrated, "downgrade", "base")
    assert current_revision(migrated) is None
    assert table_names(migrated) <= {"alembic_version"}
    run_alembic(migrated, "upgrade", "head")
    assert current_revision(migrated) == head


def test_models_match_migrations(migrated: Engine) -> None:
    with migrated.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_cli_path_commits_the_migration(
    migrated: Engine, database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: SQL executed before Alembic's transaction left it uncommitted."""
    run_alembic(migrated, "downgrade", "base")
    password = database_settings.postgres_migration_password.get_secret_value()
    values = {
        "POSTGRES_HOST": database_settings.postgres_host,
        "POSTGRES_PORT": str(database_settings.postgres_port),
        "POSTGRES_DB": database_settings.postgres_db,
        "POSTGRES_MIGRATION_USER": database_settings.postgres_migration_user,
        "POSTGRES_MIGRATION_PASSWORD": password,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logging"] = False
    command.upgrade(config, "head")  # no connection passed: env.py builds its own engine
    assert current_revision(migrated) is not None  # seen from a separate connection


def test_schema_owned_by_migration_role_and_closed_to_the_application_role(
    migrated: Engine, database_settings: Settings
) -> None:
    with migrated.connect() as conn:
        owner = conn.execute(
            text("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'public'")
        ).scalar_one()
    assert owner == database_settings.postgres_migration_user
    app_engine = create_engine(application_url(database_settings))
    try:
        with app_engine.connect() as conn, pytest.raises(ProgrammingError) as error:
            conn.execute(text("CREATE TABLE app_role_probe (id int)"))
        assert error.value.orig is not None
        assert error.value.orig.sqlstate == "42501"  # insufficient_privilege
    finally:
        app_engine.dispose()


def test_migration_files_use_numbered_revision_ids() -> None:
    versions = Path(ALEMBIC_INI).parent / "migrations" / "versions"
    for path in versions.glob("*.py"):
        number = path.name.split("_", 1)[0]
        assert number.isdigit(), path.name
        assert len(number) == 4, path.name
