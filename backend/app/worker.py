"""Background worker entry point: `python -m app.worker` (ADR-0016, SHOP-052).

Runs the job loop and the schedule tick in one process, without FastAPI. SIGTERM and SIGINT stop
claiming new jobs, let the current one finish for up to SHUTDOWN_TIMEOUT_SECONDS, then release it
back to the queue. Health signal: the job loop (also during a long job) touches a heartbeat file
and the schedule loop touches a second one after each tick; the Compose healthcheck (`python -m
app.worker_health`) and `python -m app.worker --healthcheck` share one rule (app/worker_health.py)
and exit 0 only while both files are fresh. A third file needs no database (`worker_health
--live`). Other processes read the same beat from the table `worker_heartbeats`
(app/platform/jobs/heartbeats.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import random
import signal
import socket
import sys
import uuid
from collections.abc import Callable
from pathlib import Path

import app.model_registry  # noqa: F401  (all tables must be known to the mapper: jobs.actor_id -> users)
from app.bootstrap_images import build_image_ingestor
from app.bootstrap_telemetry import ProcessTelemetry, provider_names, start_tracing
from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.core.telemetry.catalog import WORKER_METRICS
from app.database.engine import Database
from app.database.redis import RedisStore
from app.handlers import build_registry, build_schedules
from app.platform.jobs import (
    LOOP_CALL_SECONDS,
    HeartbeatReporter,
    JobQueue,
    JobRepository,
    LoopTurns,
    RetryPolicy,
    Scheduler,
    Worker,
    WorkerPulse,
)
from app.platform.jobs.retry import utc_now
from app.worker_health import healthy, live_heartbeat_path, scheduler_heartbeat_path

logger = logging.getLogger(__name__)
SCHEDULER_TICK_SECONDS = 15.0


def retry_policy(settings: Settings) -> RetryPolicy:
    return RetryPolicy(
        max_attempts=settings.job_max_attempts,
        base_seconds=settings.job_backoff_base_seconds,
        cap_seconds=settings.job_backoff_cap_seconds,
        max_total_seconds=settings.job_max_total_duration_seconds,
    )


def heartbeat_writer(path: Path) -> Callable[..., None]:
    def beat(at: float | None = None) -> None:
        try:
            path.touch()
            os.utime(path, None if at is None else (at, at))
        except OSError:
            logger.warning("Heartbeat file not writable")

    return beat


async def schedule_loop(
    scheduler: Scheduler,
    stop: asyncio.Event,
    tick_seconds: float,
    on_tick: Callable[[], None] | None = None,
    on_turn: Callable[[], None] | None = None,
) -> None:
    """Tick the scheduler until `stop`; `on_tick` (its heartbeat) runs after each good tick,
    `on_turn` after every tick, because each one ends by itself."""
    while not stop.is_set():
        try:
            async with asyncio.timeout(LOOP_CALL_SECONDS):
                await scheduler.tick()
            if on_tick is not None:
                on_tick()
        except Exception:  # a failed tick is retried on the next one
            logger.exception("Schedule tick failed")
        if on_turn is not None:
            on_turn()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=tick_seconds)


async def run_worker(settings: Settings, stop: asyncio.Event) -> None:
    """Run until `stop` is set, then shut down gracefully."""
    telemetry = ProcessTelemetry(start_tracing(settings, "eshop-worker"))
    database, redis = Database(settings), RedisStore(settings)
    ingestor = build_image_ingestor(settings, redis)
    policy = retry_policy(settings)
    claim_file = Path(settings.worker_heartbeat_file)
    turns = LoopTurns(heartbeat_writer(live_heartbeat_path(claim_file)), ("jobs", "schedules"))
    pulse = WorkerPulse(heartbeat_writer(claim_file), on_turn=lambda: turns.turn("jobs"))
    repository = JobRepository(database.sessions, policy, utc_now, random.uniform)
    registry = build_registry(settings, database, redis, ingestor)
    telemetry.use_metrics(
        settings,
        settings.worker_metrics_port,
        database,
        WORKER_METRICS,
        {"job_type": registry.job_types(), "provider": provider_names(settings)},
    )
    worker = Worker(
        repository,
        registry,
        worker_id=f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}",
        lease_seconds=settings.job_lease_seconds,
        poll_interval_seconds=settings.job_poll_interval_seconds,
        pulse=pulse,
    )
    reporter = HeartbeatReporter(database.sessions, worker.worker_id, pulse)
    scheduler = Scheduler(
        database.sessions,
        JobQueue(policy),
        build_schedules(settings),
        missed_window_seconds=settings.job_schedule_missed_window_seconds,
    )
    telemetry.start()
    pulse.beat()
    reporting = asyncio.create_task(reporter.run())
    tasks = [
        asyncio.create_task(worker.run(stop)),
        asyncio.create_task(
            schedule_loop(
                scheduler,
                stop,
                SCHEDULER_TICK_SECONDS,
                on_tick=heartbeat_writer(scheduler_heartbeat_path(claim_file)),
                on_turn=lambda: turns.turn("schedules"),
            )
        ),
    ]
    try:
        await stop.wait()
        _, pending = await asyncio.wait(tasks, timeout=settings.shutdown_timeout_seconds)
        for task in (*pending, reporting):  # grace period over: the running job is released
            task.cancel()
        await asyncio.gather(*tasks, reporting, return_exceptions=True)
        await reporter.farewell()
    finally:
        if ingestor is not None:
            await ingestor.aclose()
        await database.dispose()
        await redis.close()
        await telemetry.close()
        logger.info("Worker shut down")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    settings = get_settings()
    if "--healthcheck" in args:
        return (
            0
            if healthy(Path(settings.worker_heartbeat_file), settings.worker_health_max_age_seconds)
            else 1
        )
    configure_logging(settings.log_level, settings.log_format, service_name="eshop-worker")

    async def runner() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await run_worker(settings, stop)

    asyncio.run(runner())
    return 0


if __name__ == "__main__":
    sys.exit(main())
