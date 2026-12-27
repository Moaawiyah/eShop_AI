"""Puts the Watchdog together, from its settings to a clean stop (SHOP-090)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

import httpx2

from app.bootstrap_telemetry import provider_names
from app.core.logging import configure_logging
from app.core.settings import Settings
from app.core.telemetry.catalog import WATCHDOG_METRICS
from app.database.engine import Database
from app.database.redis import RedisStore
from app.database.urls import watchdog_url
from app.platform.telemetry import MetricsServer, PrometheusMetrics
from app.watchdog.probes import Questions
from app.watchdog.report import Report
from app.watchdog.rounds import Rounds
from app.watchdog.schedules import watched_schedules
from app.watchdog.settings import WatchdogProcessSettings

logger = logging.getLogger(__name__)
CONNECTIONS = 2  # the ping and the job numbers run side by side
CLOSE_SECONDS = 2.0
REFUSED = 2


def account_problems(settings: Settings) -> list[str]:
    """The Watchdog never runs with the rights of another role. Names settings, never values."""
    problems = []
    database_password = settings.watchdog_postgres_password.get_secret_value()
    redis_password = settings.watchdog_redis_password.get_secret_value()
    if not database_password:
        problems.append("WATCHDOG_POSTGRES_PASSWORD is not set")
    if not redis_password:
        problems.append("WATCHDOG_REDIS_PASSWORD is not set")
    if settings.watchdog_postgres_user in {
        settings.postgres_user,
        settings.postgres_migration_user,
        settings.mcp_postgres_user,
        "postgres",
    }:
        problems.append("WATCHDOG_POSTGRES_USER must be a role of its own")
    if settings.watchdog_redis_user == settings.redis_user:
        problems.append("WATCHDOG_REDIS_USER must be a user of its own")
    return problems


def own_accounts(settings: Settings) -> Settings:
    """The settings of the shared clients, with the Watchdog's Redis user and small limits."""
    return settings.model_copy(
        update={
            "redis_user": settings.watchdog_redis_user,
            "redis_password": settings.watchdog_redis_password,
            "redis_timeout_seconds": settings.watchdog_limit_seconds,
            "database_pool_size": CONNECTIONS,
            "database_max_overflow": 0,
            "database_statement_timeout_ms": max(100, int(settings.watchdog_limit_seconds * 1000)),
        }
    )


async def watch(settings: Settings, stop: asyncio.Event) -> int:
    """Run until `stop` is set. Returns the exit code."""
    mine = own_accounts(settings)
    database = Database(mine, watchdog_url(settings), read_only=True)
    redis = RedisStore(mine)
    http = httpx2.AsyncClient(
        timeout=settings.watchdog_limit_seconds,
        follow_redirects=False,
        trust_env=False,  # no proxy: this call never leaves the system
        limits=httpx2.Limits(max_keepalive_connections=0),
    )
    report = Report(settings.watchdog_interval_seconds, settings.watchdog_limit_seconds)
    metrics = PrometheusMetrics(
        WATCHDOG_METRICS,
        {
            "provider": provider_names(settings),
            "schedule": {spec.name for spec in watched_schedules(settings)},
        },
        [(WATCHDOG_METRICS, report.reading)],
    )
    server = MetricsServer(
        settings.metrics_host,
        settings.watchdog_port,
        metrics.exposition,
        {"/status": report.status, "/health/live": report.liveness},
    )
    server.start()
    try:
        if server.port is None:
            logger.error("Watchdog stops: nobody could read what it finds")
            return 1
        logger.info("Watchdog started")
        await Rounds(settings, Questions(settings, database, redis, http), report).run(stop)
        return 0
    finally:
        await asyncio.to_thread(server.stop)
        with contextlib.suppress(Exception):
            async with asyncio.timeout(CLOSE_SECONDS):
                await asyncio.gather(
                    http.aclose(), redis.close(), database.dispose(), return_exceptions=True
                )
        logger.info("Watchdog shut down")


def main() -> int:
    settings = WatchdogProcessSettings()
    configure_logging(settings.log_level, settings.log_format, service_name="eshop-watchdog")
    if problems := account_problems(settings):
        logger.error("Watchdog not started: %s", "; ".join(problems))
        return REFUSED

    async def runner() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        return await watch(settings, stop)

    return asyncio.run(runner())
