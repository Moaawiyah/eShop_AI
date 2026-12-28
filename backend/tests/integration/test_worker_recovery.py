"""Lost packets: requests vanish, then the network is back. The worker's loops must come back too.

A connection whose request was lost never gets an answer, although new connections work.
"""

from __future__ import annotations

import asyncio
import signal
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.test_worker_live_probe import probe
from tests.integration.test_worker_liveness import enqueue, one, running, wait_for, worker
from tests.redis_fault_proxy import FaultProxy, fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]
STOP_BOUND_SECONDS = 25  # the container is killed 30 s after SIGTERM


@pytest.fixture
async def proxy(database_settings: Settings) -> AsyncIterator[FaultProxy]:
    async with fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as p:
        yield p


def through(settings: Settings, proxy: FaultProxy) -> Settings:
    return settings.model_copy(update={"postgres_host": "127.0.0.1", "postgres_port": proxy.port})


async def test_an_idle_worker_takes_a_new_job_after_lost_packets(
    clean_tables: Engine, database_settings: Settings, proxy: FaultProxy, tmp_path: Path
) -> None:
    with worker(through(database_settings, proxy), tmp_path) as process:
        await asyncio.to_thread(wait_for, lambda: probe(tmp_path) == 0)
        proxy.hung = True
        await asyncio.sleep(17)  # both loops have sent something by now
        proxy.hung = False
        await asyncio.to_thread(enqueue, clean_tables, "demo.long", 1)
        done = "SELECT 1 FROM jobs WHERE job_type = 'demo.long' AND status = 'succeeded'"
        await asyncio.to_thread(wait_for, lambda: one(clean_tables, done), 45)
        assert await asyncio.to_thread(probe, tmp_path, "--live") == 0
        ticked = (tmp_path / "beat.scheduler").stat().st_mtime
        await asyncio.to_thread(
            wait_for, lambda: (tmp_path / "beat.scheduler").stat().st_mtime > ticked, 45
        )
        assert process.poll() is None


async def test_a_running_job_keeps_its_shortest_lease_after_lost_packets(
    clean_tables: Engine, database_settings: Settings, proxy: FaultProxy, tmp_path: Path
) -> None:
    """A second worker is waiting to take the job over."""
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    with worker(through(database_settings, proxy), first):
        await asyncio.to_thread(enqueue, clean_tables, "demo.long", 25)
        await asyncio.to_thread(wait_for, lambda: running(clean_tables, "demo.long"))
        with worker(database_settings, second):
            proxy.hung = True
            await asyncio.sleep(6)  # longer than the time between two renewals
            proxy.hung = False
            done = "SELECT attempts FROM jobs WHERE job_type = 'demo.long' AND status = 'succeeded'"
            job = await asyncio.to_thread(wait_for, lambda: one(clean_tables, done), 60)
    assert job.attempts == 1


async def test_an_idle_worker_stops_in_time_while_the_database_is_silent(
    clean_tables: Engine, database_settings: Settings, proxy: FaultProxy, tmp_path: Path
) -> None:
    with worker(through(database_settings, proxy), tmp_path) as process:
        await asyncio.to_thread(wait_for, lambda: probe(tmp_path) == 0)
        proxy.hung = True
        await asyncio.sleep(3)
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        assert await asyncio.to_thread(process.wait, 60) == 0
        assert time.monotonic() - started < STOP_BOUND_SECONDS
