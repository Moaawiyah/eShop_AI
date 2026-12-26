"""What other processes see of a real worker: busy, hung, killed and stopped (R-A3, ADR-0027)."""

from __future__ import annotations

import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.worker_health import fresh
from tests.integration.test_worker_process import BACKEND_DIR, _environment
from tests.log_leak_capture import capture_process_output

ENQUEUE = text(
    "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at)"
    " VALUES (:type, jsonb_build_object('seconds', cast(:seconds AS int)), 'queued', 0, 5, now())"
)


def one(engine: Engine, statement: str) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(statement)).one_or_none()


def wait_for(condition: Callable[[], Any], seconds: float = 30) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := condition():
            return value
        time.sleep(0.1)
    raise AssertionError("condition not met in time")


def enqueue(engine: Engine, job_type: str, seconds: int) -> None:
    with engine.begin() as conn:
        conn.execute(ENQUEUE, {"type": job_type, "seconds": seconds})


def running(engine: Engine, job_type: str) -> bool:
    row = one(engine, f"SELECT status FROM jobs WHERE job_type = '{job_type}'")  # noqa: S608
    return row is not None and row.status == "running"


@contextmanager
def worker(settings: Settings, folder: Path, **extra: str) -> Iterator[subprocess.Popen[bytes]]:
    environment = {**_environment(folder / "beat", settings), "JOB_LEASE_SECONDS": "15", **extra}
    log = folder / "worker.log"
    with log.open("a") as handle:
        process = subprocess.Popen(
            [sys.executable, "-m", "tests.integration.worker_with_demo_jobs"],
            cwd=BACKEND_DIR,
            env=environment,
            stdout=handle,
            stderr=subprocess.STDOUT,
        )
    try:
        yield process
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        capture_process_output("worker", log.read_text(), environment)


def heartbeat(engine: Engine) -> Any:
    return one(
        engine,
        "SELECT worker_id, state, last_beat_at, now() - last_beat_at AS age"
        " FROM worker_heartbeats ORDER BY started_at DESC LIMIT 1",
    )


def test_a_long_job_is_healthy_and_a_blocked_process_is_not(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    beat = tmp_path / "beat"
    with worker(database_settings, tmp_path):
        enqueue(clean_tables, "demo.long", 20)
        wait_for(lambda: running(clean_tables, "demo.long"))
        time.sleep(17)  # longer than the lease and the health limit used below
        assert running(clean_tables, "demo.long")
        assert fresh(beat, 7)
        wait_for(lambda: not running(clean_tables, "demo.long"))
        enqueue(clean_tables, "demo.blocked", 60)
        wait_for(lambda: running(clean_tables, "demo.blocked"))
        time.sleep(8)
        assert not fresh(beat, 7)
        age = heartbeat(clean_tables).age.total_seconds()
        assert age > 7  # the Watchdog sees the same


def test_a_killed_worker_goes_stale_and_its_job_is_taken_over(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    with worker(database_settings, tmp_path) as process:
        enqueue(clean_tables, "demo.long", 60)
        wait_for(lambda: running(clean_tables, "demo.long"))
        first = wait_for(lambda: (row := heartbeat(clean_tables)) and row.state == "busy" and row)
        process.send_signal(signal.SIGKILL)
        process.wait()
    time.sleep(2)
    dead = heartbeat(clean_tables)
    assert (dead.worker_id, dead.state) == (first.worker_id, "busy")  # not "stopped"
    assert dead.age.total_seconds() >= 2
    with worker(database_settings, tmp_path, JOB_BACKOFF_BASE_SECONDS="0.1"):
        wait_for(
            lambda: one(
                clean_tables,
                "SELECT 1 FROM jobs WHERE status = 'running' AND attempts = 2",
            )
        )
        owner = one(clean_tables, "SELECT locked_by FROM jobs WHERE job_type = 'demo.long'")
        assert owner.locked_by != first.worker_id
    outcomes = one(
        clean_tables,
        "SELECT array_agg(outcome ORDER BY id) AS all FROM job_attempts"
        " WHERE job_id = (SELECT id FROM jobs WHERE job_type = 'demo.long')",
    )
    assert outcomes.all == ["lease_expired", "running"]


def test_a_stopped_worker_says_so_and_releases_its_job(
    clean_tables: Engine, database_settings: Settings, tmp_path: Path
) -> None:
    with worker(database_settings, tmp_path, SHUTDOWN_TIMEOUT_SECONDS="1") as process:
        enqueue(clean_tables, "demo.long", 60)
        wait_for(lambda: running(clean_tables, "demo.long"))
        wait_for(lambda: heartbeat(clean_tables))
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 0
    assert heartbeat(clean_tables).state == "stopped"
    job = one(clean_tables, "SELECT status, attempts FROM jobs WHERE job_type = 'demo.long'")
    assert (job.status, job.attempts) == ("queued", 0)
