"""Connection URLs for the application and migration roles (ADR-0011).

`URL.create` escapes credentials, so passwords never need manual quoting.
"""

from __future__ import annotations

from sqlalchemy.engine import URL

from app.core.settings import SHARED_ENVIRONMENTS, Settings

DRIVER = "postgresql+psycopg"
DEAD_PATH: dict[str, object] = {
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "tcp_user_timeout": 60_000,
}


def application_url(settings: Settings, database: str | None = None) -> URL:
    """URL of the application role: data privileges only."""
    return URL.create(
        DRIVER,
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database or settings.postgres_db,
    )


def migration_url(settings: Settings, database: str | None = None) -> URL:
    """URL of the migration role: owns the schema.

    Only the migration entry point holds this password, so it is validated
    here rather than in `Settings` (the backend must start without it)."""
    password = settings.postgres_migration_password.get_secret_value()
    if settings.app_env in SHARED_ENVIRONMENTS and not password:
        raise ValueError("POSTGRES_MIGRATION_PASSWORD must be set in staging and production")
    return URL.create(
        DRIVER,
        username=settings.postgres_migration_user,
        password=password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database or settings.postgres_db,
    )


def mcp_url(settings: Settings, database: str | None = None) -> URL:
    """URL of the SELECT-only role of the external MCP server (SHOP-082, ADR-0021)."""
    return URL.create(
        DRIVER,
        username=settings.mcp_postgres_user,
        password=settings.mcp_postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database or settings.postgres_db,
    )


def watchdog_url(settings: Settings, database: str | None = None) -> URL:
    """URL of the read-only role of the Watchdog (SHOP-090, ADR-0028)."""
    return URL.create(
        DRIVER,
        username=settings.watchdog_postgres_user,
        password=settings.watchdog_postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database or settings.postgres_db,
    )


def connect_args(settings: Settings, read_only: bool = False) -> dict[str, object]:
    """libpq options: connect timeout, dead-path detection and a server-side statement timeout.

    The kernel ends a connection whose other side is gone after about a minute (libpq ignores what
    the system lacks). It never cuts a slow query, because a living server still acknowledges.

    `read_only` makes every transaction read-only by default (the external MCP
    process and the Watchdog)."""
    options = f"-c statement_timeout={settings.database_statement_timeout_ms}"
    if read_only:
        options += " -c default_transaction_read_only=on"
    return {
        "connect_timeout": settings.database_connect_timeout_seconds,
        "options": options,
        **DEAD_PATH,
    }
