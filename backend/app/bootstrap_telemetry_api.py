"""What the API reports (SHOP-088): the closed label sets and its own view of its dependencies.

The numbers of the whole system come from the Watchdog (SHOP-090, ADR-0028): alerts on them have to
work while the API is down.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.bootstrap_telemetry import ProcessTelemetry, provider_names
from app.core.readiness import Readiness
from app.core.settings import Settings
from app.core.telemetry import catalog, metrics
from app.core.telemetry.catalog import API_METRICS, UNMATCHED_ROUTE
from app.integrations.mcp.registry import UNREGISTERED
from app.modules.ai.stream_slots import RULE as STREAM_RULE
from app.modules.ai.tools import CATALOG_TOOL_NAMES
from app.platform.telemetry import Reading, Source


def dependency_source(readiness: Readiness) -> Source:
    async def read() -> Reading:
        return {
            (catalog.DEPENDENCY_UP, (("dependency", name),)): float(up)
            for name, up in (await readiness.results()).items()
        }

    return read


def use_api_metrics(app: FastAPI, settings: Settings) -> None:
    """After the routes are known."""
    telemetry: ProcessTelemetry = app.state.telemetry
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
        },
        {"dependencies": dependency_source(app.state.readiness)},
    )
    # Known from the start with 0: `rate()` does not see the first errors of a series that begins
    # with them. Only the 5xx class, one series for each operation.
    for method, path in operations:
        metrics.count(catalog.HTTP_REQUESTS, 0, method=method, route=path, status_class="5xx")
