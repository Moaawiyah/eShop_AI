"""Helpers for job runner tests: a controllable clock, fixed jitter and quick builders."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.engine import Database
from app.platform.jobs import (
    JobHandler,
    JobQueue,
    JobRegistry,
    JobRepository,
    RetryPolicy,
    Worker,
    WorkerPulse,
)

START = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
POLICY = RetryPolicy(max_attempts=3, base_seconds=10, cap_seconds=100, max_total_seconds=3600)


class FakeClock:
    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def full_delay(_: float, high: float) -> float:
    """Jitter source that always waits the whole ceiling."""
    return high


class Harness:
    """Queue, repository, registry and workers wired to one database and clock."""

    def __init__(self, database: Database, clock: FakeClock, policy: RetryPolicy = POLICY) -> None:
        self.sessions: async_sessionmaker[AsyncSession] = database.sessions
        self.clock = clock
        self.queue = JobQueue(policy, clock)
        self.registry = JobRegistry()
        self.repository = JobRepository(self.sessions, policy, clock, full_delay)

    def worker(
        self,
        name: str = "w1",
        lease_seconds: float = 30,
        on_beat: Callable[[], None] | None = None,
        max_job_seconds: float = 3600,
    ) -> Worker:
        return Worker(
            self.repository,
            self.registry,
            worker_id=name,
            lease_seconds=lease_seconds,
            poll_interval_seconds=0.05,
            pulse=WorkerPulse(on_beat, self.clock),
            max_job_seconds=max_job_seconds,
        )

    def handle(self, job_type: str, handler: JobHandler) -> None:
        self.registry.register(job_type, handler)

    async def enqueue(self, job_type: str = "demo", **kwargs: object) -> int:
        async with self.sessions() as session:
            result = await self.queue.enqueue(session, job_type, **kwargs)  # type: ignore[arg-type]
            await session.commit()
            return result.job.id

    async def detail(self, job_id: int):  # type: ignore[no-untyped-def]
        async with self.sessions() as session:
            detail = await self.queue.get(session, job_id)
        assert detail is not None
        return detail


async def insert_user(session: AsyncSession, email: str = "ops@example.test") -> int:
    row = await session.execute(
        text(
            "INSERT INTO users (email, display_name, password_hash) "
            "VALUES (:email, 'Ops', :hash) RETURNING id"
        ),
        {"email": email, "hash": "$argon2id$v=19$m=8,t=1,p=1$c29tZXNhbHQ$b2xkaGFzaG9sZGhhc2hvbGQ"},
    )
    await session.commit()
    return int(row.scalar_one())


Handler = Callable[..., object]
