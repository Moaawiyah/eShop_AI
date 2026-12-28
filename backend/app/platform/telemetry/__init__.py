"""The implementations behind `app.core.telemetry` (SHOP-088, ADR-0028).

The only package that imports Prometheus and OpenTelemetry (import-linter contract).
`app.bootstrap_telemetry` builds them; everything else uses `app.core.telemetry`.
"""

from app.platform.telemetry.exposition import MetricsServer, Page
from app.platform.telemetry.otel import OtelTracer, build_tracer
from app.platform.telemetry.prometheus import PrometheusMetrics
from app.platform.telemetry.sampler import Reading, Source, SystemSampler

__all__ = [
    "MetricsServer",
    "OtelTracer",
    "Page",
    "PrometheusMetrics",
    "Reading",
    "Source",
    "SystemSampler",
    "build_tracer",
]
