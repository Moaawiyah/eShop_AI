"""Safety guard: performance data goes only into a dedicated `*_perf` database."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings

PERF_DATABASE_SUFFIX = "_perf"
# Integration tests load small datasets into their own `*_test` database.
CLEARABLE_SUFFIXES = (PERF_DATABASE_SUFFIX, "_test")


class RefusedError(RuntimeError):
    """The configured target is not allowed; the message is safe to log."""


def ensure_perf_target(settings: Settings) -> None:
    """Raise unless the configured database is a `*_perf` database outside production."""
    if settings.app_env == "production":
        raise RefusedError("refusing to run: APP_ENV is production")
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
