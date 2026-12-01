"""Alembic environment (SHOP-023, ADR-0011).

Online migrations only, as the migration role. Tests pass an open
connection in `config.attributes["connection"]`; otherwise the URL comes
from the typed settings. Model modules are imported so autogenerate and
`alembic check` see every table.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, create_engine, pool

from app.core.settings import get_settings
from app.database.urls import migration_url
from app.model_registry import metadata

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = metadata
LOCK_TIMEOUT = "5s"  # fail fast instead of queueing behind long-running transactions


def run_with(connection: Connection) -> None:
    """Run inside Alembic's transaction; executing SQL before it would open an
    outer transaction that Alembic never commits."""
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        run_with(connection)
        return
    engine = create_engine(migration_url(get_settings()), poolclass=pool.NullPool)
    with engine.connect() as conn:
        run_with(conn)


if context.is_offline_mode():
    raise SystemExit("Offline (SQL script) migrations are not supported; run them online.")
run_migrations_online()
