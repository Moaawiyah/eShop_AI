"""Alembic environment (SHOP-023, ADR-0011).

Online migrations only, as the migration role. Tests pass an open
connection in `config.attributes["connection"]`; otherwise the URL comes
from the typed settings. Model modules are imported so autogenerate and
`alembic check` see every table. Runs exclude each other and wait a limited time
for PostgreSQL (`app/database/migration_guard.py`).
"""

from __future__ import annotations

import logging
from logging.config import fileConfig

from alembic import context
from alembic.util import CommandError
from sqlalchemy import Connection, create_engine, pool

from app.core.settings import get_settings
from app.database.migration_guard import (
    MigrationNotStartedError,
    connect_when_ready,
    lock_migrations,
    newer_revision,
)
from app.database.urls import migration_url
from app.model_registry import metadata

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = metadata
LOCK_TIMEOUT = "5s"  # fail fast instead of queueing behind long-running transactions


def database_is_newer() -> bool:
    """A rollback runs `upgrade head` of an older image; allowed only by the setting."""
    command = getattr(config.cmd_opts, "cmd", None)
    is_upgrade = command is not None and command[0].__name__ == "upgrade"
    if not (is_upgrade and getattr(config.cmd_opts, "revision", None) == "head"):
        return False
    if not get_settings().migration_allow_newer_database:
        return False
    scripts = context.script
    revision = newer_revision(
        context.get_context().get_current_heads(),
        {script.revision for script in scripts.walk_revisions()},
        scripts.get_heads(),
    )
    if revision is None:
        return False
    logging.getLogger("alembic.guard").warning(
        "Database is at revision %s, newer than this image (%s); nothing was changed",
        revision,
        scripts.get_current_head(),
    )
    return True


def run_with(connection: Connection) -> None:
    """Run inside Alembic's transaction; executing SQL before it would open an
    outer transaction that Alembic never commits."""
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        lock_migrations(connection)  # before Alembic reads the current revision
        if database_is_newer():
            return
        context.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        run_with(connection)
        return
    settings = get_settings()
    engine = create_engine(
        migration_url(settings),
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": settings.database_connect_timeout_seconds},
    )
    try:
        with connect_when_ready(engine) as conn:
            run_with(conn)
    except MigrationNotStartedError as error:
        raise CommandError(str(error)) from None  # one line and a non-zero exit code


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) migrations are not supported; run them online.")
run_migrations_online()
