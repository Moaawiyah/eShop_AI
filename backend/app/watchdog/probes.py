"""The questions of one round, each with its own time limit (SHOP-090).

A probe that is late is cancelled and left behind: the round does not wait for its clean-up (a
silent PostgreSQL connection takes the driver a moment). The same question is not asked again
before the old one has ended, so there is never more than one of each.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

import httpx2
from sqlalchemy import text

from app.core.settings import Settings
from app.database.engine import Database
from app.database.redis import RedisStore
from app.database.stats import server_connections
from app.platform.gatekeeper import BudgetReading, GatekeeperConfig, budget_readings
from app.platform.jobs import JobSignals, JobStats, job_signals, job_stats
from app.watchdog.schedules import watched_schedules

TIMEOUT = "timeout"
STILL_BUSY = "still_busy"


class PublicPortSilentError(Exception):
    """The API's process answers, its public port does not."""


@dataclass(frozen=True, slots=True)
class Answer[T]:
    """Either a value and its time, or a word for what went wrong (at most the type of an error)."""

    value: T | None
    seconds: float = 0.0
    error: str | None = None


class Probe[T]:
    def __init__(self, ask: Callable[[], Awaitable[T]], limit_seconds: float) -> None:
        self._ask = ask
        self._limit = limit_seconds
        self._task: asyncio.Task[T] | None = None

    async def _run(self) -> T:
        return await self._ask()

    async def answer(self) -> Answer[T]:
        """Never raises (except when cancelled) and never takes longer than the limit."""
        if self._task is not None and not self._task.done():
            return Answer(None, error=STILL_BUSY)
        started = time.monotonic()
        task = self._task = asyncio.create_task(self._run())
        task.add_done_callback(_forget)
        try:
            done, _ = await asyncio.wait({task}, timeout=self._limit)
        except asyncio.CancelledError:
            task.cancel()
            raise
        if not done:
            task.cancel()
            return Answer(None, error=TIMEOUT)
        if task.cancelled():
            return Answer(None, error=TIMEOUT)
        if (error := task.exception()) is not None:
            return Answer(None, error=type(error).__name__)
        return Answer(task.result(), time.monotonic() - started)


def _forget(task: asyncio.Task[object]) -> None:
    """Take the result of a late probe, or asyncio logs it with its message."""
    if not task.cancelled():
        task.exception()


@dataclass(frozen=True, slots=True)
class JobReading:
    at: datetime
    stats: JobStats
    signals: JobSignals
    connections: int
    connections_limit: int


class Questions:
    def __init__(
        self, settings: Settings, database: Database, redis: RedisStore, http: httpx2.AsyncClient
    ) -> None:
        self._database = database
        self._redis = redis
        self._http = http
        self._ready_url = f"{settings.watchdog_api_url}/ready"
        self._schedules = watched_schedules(settings)
        self._budgets = GatekeeperConfig.from_settings(settings)
        self._silent = timedelta(seconds=settings.watchdog_worker_silent_seconds)
        self._model_provider = settings.llm_provider

    async def ask_database(self) -> bool:
        async with self._database.session() as session:
            await session.execute(text("SELECT 1"))
        return True

    async def ask_jobs(self) -> JobReading:
        now = datetime.now(UTC)
        async with self._database.session() as session:
            stats = await job_stats(session, self._schedules, now)
            signals = await job_signals(session, now, self._silent)
            used, limit = await server_connections(session)
        return JobReading(now, stats, signals, used, limit)

    async def ask_redis(self) -> bool:
        return bool(await self._redis.client.ping())

    async def ask_budgets(self) -> list[BudgetReading]:
        return await budget_readings(self._redis, self._budgets, self._model_provider, time.time)

    async def ask_api(self) -> bool:
        """True when the API calls itself ready. Its answer is not read, only the status.

        Its metrics port is asked, which asks the public port (`bootstrap_telemetry_api`)."""
        async with self._http.stream("GET", self._ready_url) as response:
            if response.status_code == HTTPStatus.GATEWAY_TIMEOUT:
                raise PublicPortSilentError
            return bool(response.status_code == HTTPStatus.OK)
