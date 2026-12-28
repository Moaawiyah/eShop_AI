"""The timer behind the system numbers: limits, outages, ages."""

from __future__ import annotations

import asyncio
import time

import pytest

from app.core.telemetry.catalog import JOBS_DEAD_LETTERS, SAMPLE_OK, WORKER_BEAT_AGE
from app.platform.telemetry import Reading, SystemSampler

pytestmark = pytest.mark.anyio
DEAD = (JOBS_DEAD_LETTERS, ())
AGE = (WORKER_BEAT_AGE, ())


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


async def good() -> Reading:
    return {DEAD: 3, AGE: 4}


def ok(name: str) -> tuple[object, object]:
    return (SAMPLE_OK, (("source", name),))


async def test_a_hanging_source_costs_its_limit_and_no_other_source() -> None:
    async def hangs() -> Reading:
        await asyncio.sleep(60)
        return {}

    sampler = SystemSampler({"budgets": hangs, "database": good}, 15, limit_seconds=0.1)
    started = time.monotonic()
    await sampler.sample()
    assert time.monotonic() - started < 1
    assert sampler.current()[DEAD] == 3
    assert sampler.current()[ok("budgets")] == 0  # type: ignore[index]
    assert sampler.current()[ok("database")] == 1  # type: ignore[index]


async def test_values_of_a_failed_source_disappear_and_come_back() -> None:
    working = True

    async def source() -> Reading:
        if not working:
            raise ConnectionError
        return await good()

    sampler = SystemSampler({"database": source}, 15)
    await sampler.sample()
    working = False
    await sampler.sample()
    assert DEAD not in sampler.current()
    assert sampler.current()[ok("database")] == 0  # type: ignore[index]
    working = True
    await sampler.sample()
    assert sampler.current()[DEAD] == 3


async def test_ages_grow_between_samples_and_old_values_expire() -> None:
    clock = Clock()
    sampler = SystemSampler({"database": good}, 10, clock=clock)
    await sampler.sample()
    clock.now += 7
    assert (sampler.current()[AGE], sampler.current()[DEAD]) == (11, 3)
    clock.now += 60  # the sampler itself has stopped
    assert DEAD not in sampler.current()


async def test_a_scrape_reads_memory_only() -> None:
    calls = 0

    async def counted() -> Reading:
        nonlocal calls
        calls += 1
        return {DEAD: 1}

    sampler = SystemSampler({"database": counted}, 10)
    await sampler.sample()
    for _ in range(50):
        sampler.current()
    assert calls == 1
