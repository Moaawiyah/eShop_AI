"""Connection URLs for the application and migration roles (ADR-0011).

`URL.create` escapes credentials, so passwords never need manual quoting.
"""

from __future__ import annotations

from sqlalchemy.engine import URL

from app.core.settings import Settings

DRIVER = "postgresql+psycopg"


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
    """URL of the migration role: owns the schema."""
    return URL.create(
        DRIVER,
        username=settings.postgres_migration_user,
        password=settings.postgres_migration_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=database or settings.postgres_db,
    )


def connect_args(settings: Settings) -> dict[str, object]:
    """libpq options: connect timeout and a server-side statement timeout."""
    return {
        "connect_timeout": settings.database_connect_timeout_seconds,
        "options": f"-c statement_timeout={settings.database_statement_timeout_ms}",
    }
