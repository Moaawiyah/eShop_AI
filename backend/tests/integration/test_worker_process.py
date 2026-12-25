"""The worker entry point: run loop, graceful SIGTERM shutdown and the health signal."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.cart.maintenance import JOB_GUEST_CART_CLEANUP
from app.platform.jobs import JobQueue, JobStatus
from app.worker import main, run_worker
from app.worker_health import scheduler_heartbeat_path
from tests.integration.jobs_support import FakeClock, Harness
from tests.log_leak_capture import capture_process_output

pytestmark = pytest.mark.anyio
BACKEND_DIR = Path(__file__).resolve().parents[2]


async def test_worker_runs_scheduled_and_queued_jobs_then_stops_on_request(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    beat_file = tmp_path / "heartbeat"
    settings = database_settings.model_copy(
        update={
            "worker_heartbeat_file": str(beat_file),
            "job_poll_interval_seconds": 0.05,
            "shutdown_timeout_seconds": 5,
        }
    )
    database = Database(settings)
    queue = JobQueue()
    try:
        async with database.session() as session:
            queued = (await queue.enqueue(session, JOB_GUEST_CART_CLEANUP, {})).job.id
            await session.commit()
        stop = asyncio.Event()
        task = asyncio.create_task(run_worker(settings, stop))
        harness = Harness(database, FakeClock(datetime.now(UTC)))
        for _ in range(100):
            await asyncio.sleep(0.1)
            if (await harness.detail(queued)).job.status == JobStatus.SUCCEEDED:
                break
        assert (await harness.detail(queued)).job.status == JobStatus.SUCCEEDED
        assert beat_file.exists()
        async with database.session() as session:
            scheduled = await queue.list_jobs(session)
        # the three enabled cleanup schedules (sessions, guest carts, staged import files)
        # fired once for the current slot
        assert sum(1 for job in scheduled.items if job.idempotency_key) == 3
        stop.set()
        await asyncio.wait_for(task, timeout=10)
    finally:
        await database.dispose()


async def _enqueue_cleanup(settings: Settings) -> int:
    database = Database(settings)
    try:
        async with database.session() as session:
            created = await JobQueue().enqueue(session, JOB_GUEST_CART_CLEANUP, {})
            await session.commit()
        return created.job.id
    finally:
        await database.dispose()


async def _wait_succeeded(settings: Settings, job_id: int) -> bool:
    database = Database(settings)
    try:
        harness = Harness(database, FakeClock(datetime.now(UTC)))
        for _ in range(100):
            if (await harness.detail(job_id)).job.status == JobStatus.SUCCEEDED:
                return True
            await asyncio.sleep(0.1)
        return False
    finally:
        await database.dispose()


def _environment(beat_file: Path, settings: Settings) -> dict[str, str]:
    """The per-test isolation removes backend variables, so pass the connection explicitly."""
    return {
        **os.environ,
        "POSTGRES_HOST": settings.postgres_host,
        "POSTGRES_PORT": str(settings.postgres_port),
        "POSTGRES_DB": settings.postgres_db,
        "POSTGRES_USER": settings.postgres_user,
        "POSTGRES_PASSWORD": settings.postgres_password.get_secret_value(),
        "REDIS_HOST": settings.redis_host,
        "REDIS_PORT": str(settings.redis_port),
        "REDIS_USER": settings.redis_user,
        "REDIS_PASSWORD": settings.redis_password.get_secret_value(),
        "WORKER_HEARTBEAT_FILE": str(beat_file),
        "JOB_POLL_INTERVAL_SECONDS": "0.1",
        "LOG_FORMAT": "json",
    }


def test_sigterm_stops_the_worker_process_cleanly(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    beat_file = tmp_path / "heartbeat"
    # Regression: a bare `python -m app.worker` must know every table (jobs reference users).
    queued = asyncio.run(_enqueue_cleanup(database_settings))
    environment = _environment(beat_file, database_settings)
    log = tmp_path / "worker.log"  # a file, not a pipe: kept for the scan even when a step fails
    with log.open("w") as handle:
        process = subprocess.Popen(
            [sys.executable, "-m", "app.worker"],
            cwd=BACKEND_DIR,
            env=environment,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    try:
        deadline = time.monotonic() + 30
        while not beat_file.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        scheduler_file = scheduler_heartbeat_path(beat_file)
        while not scheduler_file.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert beat_file.exists(), "worker never reported healthy"
        assert scheduler_file.exists(), "scheduler never reported healthy"
        health = subprocess.run(
            [sys.executable, "-m", "app.worker", "--healthcheck"],
            cwd=BACKEND_DIR,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        capture_process_output("worker", health.stdout + health.stderr)
        assert health.returncode == 0
        assert asyncio.run(_wait_succeeded(database_settings, queued)), "job was not processed"
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=20)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        output = log.read_text()
        capture_process_output("worker", output, environment)  # AC-036
    assert process.returncode == 0
    assert "Worker shut down" in output
    assert "Traceback" not in output


def test_healthcheck_fails_without_a_fresh_heartbeat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    beat_file = tmp_path / "missing"
    monkeypatch.setenv("WORKER_HEARTBEAT_FILE", str(beat_file))
    assert main(["--healthcheck"]) == 1
    beat_file.touch()
    assert main(["--healthcheck"]) == 1  # the scheduler has not reported
    scheduler_heartbeat_path(beat_file).touch()
    assert main(["--healthcheck"]) == 0
    os.utime(beat_file, (1, 1))
    assert main(["--healthcheck"]) == 1
