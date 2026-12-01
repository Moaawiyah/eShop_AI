"""Safety guard: performance data goes only into a dedicated `*_perf` database."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings

PERF_DATABASE_SUFFIX = "_perf"
# Integration tests load small datasets into their own `*_test` database.
CLEARABLE_SUFFIXES = (PERF_DATABASE_SUFFIX, "_test")
ALLOWED_ENVIRONMENTS = frozenset({"development", "test"})
# The local Compose database (from the host, or from a container on the Compose network).
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "postgres"})


class RefusedError(RuntimeError):
    """The configured target is not allowed; the message is safe to log."""


def ensure_perf_target(settings: Settings) -> None:
    """Raise unless the target is a local `*_perf` database in a development or test
    environment: reloading deletes every catalog row of that database."""
    if settings.app_env not in ALLOWED_ENVIRONMENTS:
        raise RefusedError(f"refusing to run: APP_ENV is {settings.app_env}")
    if settings.postgres_host not in LOCAL_HOSTS:
        raise RefusedError("refusing to run: POSTGRES_HOST is not the local database")
    if not settings.postgres_db.endswith(PERF_DATABASE_SUFFIX):
        raise RefusedError(
            f"refusing to run: database {settings.postgres_db!r} does not end in "
            f"{PERF_DATABASE_SUFFIX!r} (set POSTGRES_DB to the performance database)"
        )


async def ensure_clearable(session: AsyncSession) -> None:
    """Second check before deleting rows: the connected database itself must be a
    performance or test database, whatever the caller's settings say."""
    name = (await session.execute(select(func.current_database()))).scalar_one()
    if not str(name).endswith(CLEARABLE_SUFFIXES):
        raise RefusedError(f"refusing to clear database {name!r}")
