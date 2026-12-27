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
from sqlalchemy.pool import QueuePool

from app.core.settings import Settings
from app.core.telemetry import tracing
from app.database.query_spans import trace_queries
from app.database.silence import SilenceGuard
from app.database.urls import application_url, connect_args

logger = logging.getLogger(__name__)

POOL_WAIT_SECONDS = 30.0  # SQLAlchemy's default, for processes without an answer limit
PING_TIMEOUT_SECONDS = 0.7  # below the readiness limit (app/core/readiness.py)


class Database:
    def __init__(
        self,
        settings: Settings,
        url: URL | None = None,
        *,
        read_only: bool = False,
        answer_limit_seconds: float | None = None,
    ) -> None:
        """`answer_limit_seconds` bounds every wait for the server or for a free
        connection (API only, `silence.py`)."""
        guard = SilenceGuard(answer_limit_seconds)
        self.engine = create_async_engine(
            url or application_url(settings),
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            # A failed connection attempt does not wake the waiters: they need the limit too.
            pool_timeout=answer_limit_seconds or POOL_WAIT_SECONDS,
            pool_pre_ping=True,
            connect_args={
                **connect_args(settings, read_only),
                "async_creator_fn": guard.connect,
            },
        )
        if tracing.enabled():
            trace_queries(self.engine.sync_engine)
        self._pool_limit = settings.database_pool_size + settings.database_max_overflow
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        # Load on the pool above is no outage, so readiness never queues behind it. One connection
        # at most, opened by the first check and kept, so it also works when the server is full.
        self._ping_engine = create_async_engine(
            url or application_url(settings),
            pool_size=1,
            max_overflow=0,
            pool_pre_ping=True,
            connect_args={
                **connect_args(settings, read_only),
                "async_creator_fn": SilenceGuard().connect,
            },
        )

    def session(self) -> AsyncSession:
        """A new session; the caller closes it (`async with`)."""
        return self.sessions()

    def pool_usage(self) -> tuple[int, int, int]:
        """`(in use, idle, limit)` of the pool, from memory (metrics, any thread)."""
        pool = self.engine.sync_engine.pool
        assert isinstance(pool, QueuePool)  # noqa: S101 - what an async engine always uses
        return pool.checkedout(), pool.checkedin(), self._pool_limit

    async def ping(self) -> bool:
        """True when `SELECT 1` succeeds within the timeout; never raises.

        Against a server that stopped answering, the False can come a little later: the driver
        first tries to cancel the query. Readiness does not wait for that."""
        try:
            async with asyncio.timeout(PING_TIMEOUT_SECONDS), self._ping_engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # any failure means not ready; details stay out of the log
            logger.warning("Database readiness check failed")
            return False
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()
        await self._ping_engine.dispose()
