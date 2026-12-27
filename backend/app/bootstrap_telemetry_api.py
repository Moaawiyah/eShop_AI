"""What the API reports (SHOP-088): the closed label sets and the numbers of the whole system."""

from __future__ import annotations

from collections.abc import Collection

from fastapi import FastAPI

from app.bootstrap_telemetry import ProcessTelemetry, provider_names
from app.core.readiness import Readiness
from app.core.settings import Settings
from app.core.telemetry import catalog, metrics
from app.core.telemetry.catalog import API_METRICS, UNMATCHED_ROUTE, Metric
from app.database.engine import Database
from app.database.stats import server_connections
from app.handlers import build_schedules
from app.integrations.mcp.registry import UNREGISTERED
from app.modules.ai.stream_slots import RULE as STREAM_RULE
from app.modules.ai.tools import CATALOG_TOOL_NAMES
from app.platform.gatekeeper import Gatekeeper
from app.platform.jobs import ScheduleSpec, job_stats
from app.platform.jobs.retry import utc_now
from app.platform.telemetry import Reading, Source

Labels = tuple[tuple[str, str], ...]


def database_source(database: Database, schedules: Collection[ScheduleSpec]) -> Source:
    async def read() -> Reading:
        now = utc_now()
        async with database.session() as session:
            jobs = await job_stats(session, schedules, now)
            used, limit = await server_connections(session)
        reading: dict[tuple[Metric, Labels], float] = {
            (catalog.DB_SERVER_CONNECTIONS, ()): used,
            (catalog.DB_SERVER_LIMIT, ()): limit,
            (catalog.JOBS_DEAD_LETTERS, ()): jobs.dead_letters,
            (catalog.WORKERS_ALIVE, ()): jobs.workers_alive,
        }
        depth = {"due": jobs.due, "scheduled": jobs.scheduled, "running": jobs.running}
        for state, count in depth.items():
            reading[(catalog.JOBS_QUEUE_DEPTH, (("state", state),))] = count
        for name, overdue in jobs.overdue.items():
            reading[(catalog.SCHEDULE_OVERDUE, (("schedule", name),))] = overdue
        if jobs.last_beat_at is not None:
            age = (now - jobs.last_beat_at).total_seconds()
            reading[(catalog.WORKER_BEAT_AGE, ())] = max(0.0, age)
        return reading

    return read


def dependency_source(readiness: Readiness) -> Source:
    async def read() -> Reading:
        return {
            (catalog.DEPENDENCY_UP, (("dependency", name),)): float(up)
            for name, up in (await readiness.results()).items()
        }

    return read


def budget_source(gatekeeper: Gatekeeper, provider: str) -> Source:
    async def read() -> Reading:
        use = await gatekeeper.budget_use(provider)
        tokens: Labels = (("provider", provider), ("budget", "tokens_day"))
        cents: Labels = (("provider", provider), ("budget", "spend_day_cents"))
        return {
            (catalog.BUDGET_USED, tokens): use.tokens,
            (catalog.BUDGET_LIMIT, tokens): use.tokens_limit,
            (catalog.BUDGET_USED, cents): use.cents,
            (catalog.BUDGET_LIMIT, cents): use.cents_limit,
        }

    return read


def use_api_metrics(app: FastAPI, settings: Settings) -> None:
    """After the routes are known. Schedules come from the settings, so the API and the worker
    need the same `SCHEDULE_*` values."""
    telemetry: ProcessTelemetry = app.state.telemetry
    schedules = build_schedules(settings)
    operations = getattr(app.state, "route_templates", {}).values()
    telemetry.use_metrics(
        settings,
        settings.metrics_port,
        app.state.database,
        API_METRICS,
        {
            "route": {UNMATCHED_ROUTE, *(path for _, path in operations)},
            "provider": provider_names(settings),
            "tool": CATALOG_TOOL_NAMES | {UNREGISTERED},
            "rule": app.state.rate_rules.scopes() | {STREAM_RULE},
            "schedule": {spec.name for spec in schedules},
        },
        {
            "dependencies": dependency_source(app.state.readiness),
            "database": database_source(app.state.database, schedules),
            "budgets": budget_source(app.state.gatekeeper, settings.llm_provider),
        },
    )
    # Known from the start with 0: `rate()` does not see the first errors of a series that begins
    # with them. Only the 5xx class, one series for each operation.
    for method, path in operations:
        metrics.count(catalog.HTTP_REQUESTS, 0, method=method, route=path, status_class="5xx")
