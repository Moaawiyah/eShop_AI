"""`python -m app.worker_health --live`: an outage of PostgreSQL never restarts the worker."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.test_database_outage import DatabaseForwarder, free_local_port
from tests.integration.test_worker_liveness import (
    BACKEND_DIR,
    enqueue,
    one,
    running,
    wait_for,
    worker,
)
from tests.redis_fault_proxy import fault_proxy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]

MAX_AGE_SECONDS = 35
OUTAGE_SECONDS = 70  # longer than the allowed age, so only real beats can pass
Restore = Callable[[], Awaitable[None]]


def probe(folder: Path, *options: str) -> int:
    environment = {
        "PATH": os.environ["PATH"],
        "WORKER_HEARTBEAT_FILE": str(folder / "beat"),
        "WORKER_HEALTH_MAX_AGE_SECONDS": str(MAX_AGE_SECONDS),
    }
    command = [sys.executable, "-m", "app.worker_health", *options]
    return subprocess.run(command, cwd=BACKEND_DIR, env=environment, check=False).returncode  # noqa: S603


@asynccontextmanager
async def outage(kind: str, settings: Settings) -> AsyncIterator[tuple[int, Restore]]:
    """A database port that refuses or never answers, and how to end that."""
    if kind == "stopped":
        forwarder = DatabaseForwarder(
            settings.postgres_host, settings.postgres_port, free_local_port()
        )
        try:
            yield forwarder.port, forwarder.start
        finally:
            await forwarder.stop()
        return
    async with fault_proxy((settings.postgres_host, settings.postgres_port)) as proxy:
        proxy.hung = True

        async def answer() -> None:
            proxy.hung = False

        yield proxy.port, answer


def replace_jobs(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE jobs CASCADE"))
    enqueue(engine, "demo.long", 1)


async def finishes_a_job(engine: Engine) -> None:
    """In a thread: TRUNCATE may wait for the lock of a worker that was just killed, and PostgreSQL
    learns of its end only through a forwarder that runs in this event loop."""
    await asyncio.to_thread(replace_jobs, engine)
    done = "SELECT 1 FROM jobs WHERE status = 'succeeded'"
    await asyncio.to_thread(wait_for, lambda: one(engine, done), 60)


async def test_an_outage_never_ends_the_worker(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    """Three workers in one outage: busy when it starts, or started while it lasts."""
    folders = {name: tmp_path / name for name in ("busy", "stopped", "silent")}
    for folder in folders.values():
        folder.mkdir()

    def through(port: int) -> Settings:
        return database_settings.model_copy(
            update={"postgres_host": "127.0.0.1", "postgres_port": port}
        )

    async with (
        fault_proxy((database_settings.postgres_host, database_settings.postgres_port)) as proxy,
        outage("stopped", database_settings) as (stopped_port, start),
        outage("silent", database_settings) as (silent_port, answer),
    ):
        with (
            worker(through(stopped_port), folders["stopped"]) as stopped,
            worker(through(silent_port), folders["silent"]) as silent,
        ):
            with worker(through(proxy.port), folders["busy"]):
                await asyncio.to_thread(enqueue, clean_tables, "demo.long", 600)
                await asyncio.to_thread(wait_for, lambda: running(clean_tables, "demo.long"))
                proxy.hung = True
                for folder in folders.values():
                    await asyncio.to_thread(wait_for, lambda f=folder: probe(f, "--live") == 0)
                deadline = time.monotonic() + OUTAGE_SECONDS
                while time.monotonic() < deadline:
                    await asyncio.sleep(5)
                    for name, folder in folders.items():
                        assert await asyncio.to_thread(probe, folder, "--live") == 0, name
                for name in ("stopped", "silent"):  # without the option nothing changed
                    assert await asyncio.to_thread(probe, folders[name]) == 1, name
            assert (stopped.poll(), silent.poll()) == (None, None)
            await start()
            await finishes_a_job(clean_tables)
            stopped.kill()
            await answer()
            await finishes_a_job(clean_tables)


async def test_a_blocked_process_is_not_alive(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    with worker(database_settings, tmp_path):
        enqueue(clean_tables, "demo.blocked", 60)
        await asyncio.to_thread(wait_for, lambda: running(clean_tables, "demo.blocked"))
        live = tmp_path / "beat.live"
        assert live.exists()
        os.utime(live, (1, 1))  # as if more than the allowed age had passed
        await asyncio.sleep(12)  # a working process beats at least every 10 s
        assert await asyncio.to_thread(probe, tmp_path, "--live") == 1
