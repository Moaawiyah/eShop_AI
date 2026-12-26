"""Process-wide async engine and session factory (ADR-0011, ARCHITECTURE 3.6).

Created by the composition root, stored on the application state and
disposed on shutdown. Creating the engine does not connect.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.settings import Settings
from app.database.urls import application_url, connect_args

logger = logging.getLogger(__name__)

PING_TIMEOUT_SECONDS = 0.7  # below the readiness limit (app/core/readiness.py)


class Database:
    def __init__(
        self, settings: Settings, url: URL | None = None, *, read_only: bool = False
    ) -> None:
        self.engine = create_async_engine(
            url or application_url(settings),
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_pre_ping=True,
            connect_args=connect_args(settings, read_only),
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    def session(self) -> AsyncSession:
        """A new session; the caller closes it (`async with`)."""
        return self.sessions()

    async def ping(self) -> bool:
        """True when `SELECT 1` succeeds within the timeout; never raises.

        Against a server that stopped answering, the False can come about 10 s later: the driver
        first tries to cancel the query and to close the connection. Readiness does not wait."""
        try:
            async with asyncio.timeout(PING_TIMEOUT_SECONDS), self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # any failure means not ready; details stay out of the log
            logger.warning("Database readiness check failed")
            return False
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()
