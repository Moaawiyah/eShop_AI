"""Helpers for telemetry tests: a tracer that keeps its spans, metrics with small label sets."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.core.telemetry import metrics, tracing
from app.core.telemetry.catalog import API_METRICS, WATCHDOG_METRICS, WORKER_METRICS, Metric
from app.platform.telemetry import OtelTracer, PrometheusMetrics

ALL_METRICS = tuple(dict.fromkeys((*API_METRICS, *WORKER_METRICS, *WATCHDOG_METRICS)))
SETS = {
    "route": {"/api/v1/products/{slug}", "unmatched"},
    "job_type": {"demo"},
    "tool": {"search_products", "unknown"},
    "provider": {"mock", "llm"},
    "rule": {"signin"},
    "schedule": {"cleanup"},
}


class KeptSpans:
    def __init__(self, sample_ratio: float = 1.0) -> None:
        self.exporter = InMemorySpanExporter()
        self.tracer = OtelTracer("test", sample_ratio, self.exporter)

    def finished(self) -> list[ReadableSpan]:
        self.tracer._provider.force_flush()
        return list(self.exporter.get_finished_spans())

    def named(self, prefix: str) -> list[ReadableSpan]:
        return [span for span in self.finished() if span.name.startswith(prefix)]

    def dump(self) -> str:
        """Everything that would leave the process."""
        return "\n".join(span.to_json() for span in self.finished())


@contextmanager
def kept_spans(sample_ratio: float = 1.0) -> Iterator[KeptSpans]:
    kept = KeptSpans(sample_ratio)
    tracing.use(kept.tracer)
    try:
        yield kept
    finally:
        tracing.use(None)
        kept.tracer.close()


@contextmanager
def recorded_metrics(**sets: Any) -> Iterator[PrometheusMetrics]:
    recorded = PrometheusMetrics(ALL_METRICS, {**SETS, **sets})
    metrics.use(recorded)
    try:
        yield recorded
    finally:
        metrics.use(None)


def value(recorded: PrometheusMetrics, metric: Metric, suffix: str = "", **labels: str) -> float:
    """0 when there is no such series."""
    return recorded.registry.get_sample_value(metric.name + suffix, labels) or 0.0


def parse(exposition: bytes | str) -> dict[tuple[str, frozenset[tuple[str, str]]], float]:
    from prometheus_client.parser import text_string_to_metric_families

    text = exposition.decode() if isinstance(exposition, bytes) else exposition
    return {
        (sample.name, frozenset(sample.labels.items())): sample.value
        for family in text_string_to_metric_families(text)
        for sample in family.samples
    }


def series(
    parsed: Mapping[tuple[str, frozenset[tuple[str, str]]], float], name: str, **labels: str
) -> float | None:
    return parsed.get((name, frozenset(labels.items())))
