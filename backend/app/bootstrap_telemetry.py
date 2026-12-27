"""Composition root for metrics and traces (SHOP-088, ADR-0028), used by the API and the worker.

Which process serves what: the API serves its own HTTP, assistant, Gatekeeper and business numbers
and, read on a timer, the state of the whole system (queue, dead letters, worker beat, schedules,
server connections, budgets). The worker serves what it did itself (jobs, imports). The system
numbers are in the API because they matter most when the worker is down.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Collection, Iterable, Mapping

from app.core.settings import Settings
from app.core.telemetry import catalog, metrics, tracing
from app.core.telemetry.catalog import Metric
from app.database.engine import Database
from app.platform.telemetry import (
    MetricsServer,
    OtelTracer,
    PrometheusMetrics,
    Reading,
    Source,
    SystemSampler,
    build_tracer,
)

SYSTEM_METRICS = (
    catalog.DB_SERVER_CONNECTIONS,
    catalog.DB_SERVER_LIMIT,
    catalog.DEPENDENCY_UP,
    catalog.SAMPLE_OK,
    catalog.JOBS_QUEUE_DEPTH,
    catalog.JOBS_DEAD_LETTERS,
    catalog.WORKER_BEAT_AGE,
    catalog.WORKERS_ALIVE,
    catalog.SCHEDULE_OVERDUE,
    catalog.BUDGET_USED,
    catalog.BUDGET_LIMIT,
)
POOL_METRICS = (catalog.DB_POOL_CONNECTIONS, catalog.DB_POOL_LIMIT)
MOCK_LLM = "mock"


def start_tracing(settings: Settings, service: str) -> OtelTracer | None:
    """Before the database and Redis clients are built: they add their spans only when it is on."""
    tracer = (
        build_tracer(service, settings.tracing_otlp_endpoint, settings.tracing_sample_ratio)
        if settings.tracing_enabled
        else None
    )
    tracing.use(tracer)
    return tracer


def pool_reading(database: Database) -> Reading:
    in_use, idle, limit = database.pool_usage()
    return {
        (catalog.DB_POOL_CONNECTIONS, (("state", "in_use"),)): in_use,
        (catalog.DB_POOL_CONNECTIONS, (("state", "idle"),)): idle,
        (catalog.DB_POOL_LIMIT, ()): limit,
    }


def provider_names(settings: Settings) -> set[str]:
    return {MOCK_LLM, settings.llm_provider, *settings.gatekeeper_providers}


class ProcessTelemetry:
    """The metrics and the tracer of one process, from start-up to shutdown."""

    def __init__(self, tracer: OtelTracer | None) -> None:
        self._tracer = tracer
        self._metrics: PrometheusMetrics | None = None
        self._server: MetricsServer | None = None
        self._sampler: SystemSampler | None = None
        self._sampling: asyncio.Task[None] | None = None

    def use_metrics(
        self,
        settings: Settings,
        port: int,
        database: Database,
        wanted: Iterable[Metric],
        known: Mapping[str, Collection[str]],
        sources: Mapping[str, Source] | None = None,
    ) -> None:
        """Install the metrics of this process, or none when they are off."""
        if settings.metrics_enabled:
            live: list[tuple[Iterable[Metric], Callable[[], Reading]]] = [
                (POOL_METRICS, lambda: pool_reading(database))
            ]
            if sources:
                self._sampler = SystemSampler(sources, settings.metrics_sample_interval_seconds)
                live.append((SYSTEM_METRICS, self._sampler.current))
            self._metrics = PrometheusMetrics(wanted, known, live)
            self._server = MetricsServer(settings.metrics_host, port, self._metrics.exposition)
        metrics.use(self._metrics)

    def start(self) -> None:
        if self._server is not None:
            self._server.start()
        if self._sampler is not None:
            self._sampling = asyncio.create_task(self._sampler.run(), name="metrics-sampler")

    async def stop_sampling(self) -> None:
        """Before the database closes."""
        if self._sampling is not None:
            self._sampling.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._sampling
            self._sampling = None

    async def close(self) -> None:
        """Last step of a shutdown: metrics off, then at most two seconds for the traces."""
        if self._server is not None:
            await asyncio.to_thread(self._server.stop)
        if self._tracer is not None:
            await asyncio.to_thread(self._tracer.close)
        if metrics.current() is self._metrics:
            metrics.use(None)
        if tracing.current() is self._tracer:
            tracing.use(None)
