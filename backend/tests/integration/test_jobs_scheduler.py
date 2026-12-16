"""Single-run schedules (SHOP-052, ADR-0016): one firing per slot across schedulers."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.platform.jobs import JobQueue, Scheduler, ScheduleSpec
from tests.integration.jobs_support import POLICY, FakeClock

pytestmark = pytest.mark.anyio
NOON = datetime(2026, 12, 16, 12, 20, tzinfo=UTC)


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


def scheduler(
    database: Database, clock: FakeClock, *specs: ScheduleSpec, window: float = 0
) -> Scheduler:
    return Scheduler(
        database.sessions,
        JobQueue(POLICY, clock),
        list(specs),
        missed_window_seconds=window,
        clock=clock,
    )


async def counts(database: Database) -> tuple[int, int]:
    async with database.session() as session:
        jobs = await session.scalar(text("SELECT count(*) FROM jobs"))
        slots = await session.scalar(text("SELECT count(*) FROM job_schedule_slots"))
    return int(jobs or 0), int(slots or 0)


async def test_two_schedulers_on_the_same_slot_fire_exactly_once(database: Database) -> None:
    spec = ScheduleSpec("hourly", "demo", 3600, enabled=True, payload={"x": 1})
    clock = FakeClock(NOON)
    fired = await asyncio.gather(*(scheduler(database, clock, spec).tick() for _ in range(6)))
    assert sum(fired) == 1
    assert await counts(database) == (1, 1)
    async with database.session() as session:
        linked = await session.scalar(
            text("SELECT count(*) FROM job_schedule_slots WHERE job_id IS NOT NULL")
        )
        payload = await session.scalar(text("SELECT payload ->> 'x' FROM jobs"))
    assert linked == 1
    assert payload == "1"


async def test_the_next_slot_fires_again_but_not_twice(database: Database) -> None:
    spec = ScheduleSpec("hourly", "demo", 3600, enabled=True)
    clock = FakeClock(NOON)
    sched = scheduler(database, clock, spec)
    assert await sched.tick() == 1
    assert await sched.tick() == 0  # same slot
    clock.advance(minutes=45)  # 13:05
    assert await sched.tick() == 1
    assert await counts(database) == (2, 2)


async def test_disabled_schedule_never_fires(database: Database) -> None:
    spec = ScheduleSpec("external", "demo", 60)  # enabled defaults to False
    assert spec.enabled is False
    assert await scheduler(database, FakeClock(NOON), spec).tick() == 0
    assert await counts(database) == (0, 0)


async def test_missed_slots_replay_only_inside_the_window(database: Database) -> None:
    spec = ScheduleSpec("frequent", "demo", 600, enabled=True)
    clock = FakeClock(NOON + timedelta(minutes=1))  # 12:21, slot 12:20
    sched = scheduler(database, clock, spec, window=1300)
    assert await sched.tick() == 3  # 12:20 plus 12:10 and 12:00 (>= 12:21 - 21m40s)
    assert await counts(database) == (3, 3)


async def test_enqueue_failure_rolls_back_the_slot(database: Database) -> None:
    class Failing(JobQueue):
        async def enqueue(self, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            raise RuntimeError("enqueue failed")

    spec = ScheduleSpec("hourly", "demo", 3600, enabled=True)
    broken = Scheduler(database.sessions, Failing(POLICY), [spec], clock=FakeClock(NOON))
    with pytest.raises(RuntimeError):
        await broken.tick()
    assert await counts(database) == (0, 0)  # slot not consumed: the next tick retries
    assert await scheduler(database, FakeClock(NOON), spec).tick() == 1
