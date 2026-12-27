"""What the API reports (SHOP-088): the closed label sets and its own view of its dependencies.

The numbers of the whole system come from the Watchdog (SHOP-090, ADR-0028): alerts on them have to
work while the API is down.
"""

from __future__ import annotations

import http.client
from http import HTTPStatus

from fastapi import FastAPI

from app.bootstrap_telemetry import ProcessTelemetry, provider_names
from app.core.readiness import Readiness
from app.core.settings import Settings
from app.core.telemetry import catalog, metrics
from app.core.telemetry.catalog import API_METRICS, UNMATCHED_ROUTE
from app.integrations.mcp.registry import UNREGISTERED
from app.modules.ai.stream_slots import RULE as STREAM_RULE
from app.modules.ai.tools import CATALOG_TOOL_NAMES
from app.platform.telemetry import Page, Reading, Source

READY_LIMIT_SECONDS = 2.0  # below WATCHDOG_LIMIT_SECONDS, so that "no answer" arrives there
LOOPBACK = {"0.0.0.0": "127.0.0.1", "::": "::1"}  # noqa: S104 - every address includes this one


def dependency_source(readiness: Readiness) -> Source:
    async def read() -> Reading:
        return {
            (catalog.DEPENDENCY_UP, (("dependency", name),)): float(up)
            for name, up in (await readiness.results()).items()
        }

    return read


def ready_page(settings: Settings) -> Page:
    """`/ready` on the metrics port: what `/health/ready` on the public port answers now.

    The Watchdog asks here, so that the frontend stays the only caller of the public port. The
    question goes through that port, because this thread also answers while the event loop hangs."""
    host = LOOPBACK.get(settings.backend_host, settings.backend_host)

    def ask() -> tuple[HTTPStatus, bytes]:
        public = http.client.HTTPConnection(
            host, settings.backend_port, timeout=READY_LIMIT_SECONDS
        )
        try:
            public.request("GET", "/health/ready")
            status = public.getresponse().status
        except (OSError, http.client.HTTPException):
            return HTTPStatus.GATEWAY_TIMEOUT, b'{"status":"no_answer"}'
        finally:
            public.close()
        if status == HTTPStatus.OK:
            return HTTPStatus.OK, b'{"status":"ready"}'
        return HTTPStatus.SERVICE_UNAVAILABLE, b'{"status":"not_ready"}'

    return ask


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
        {"/ready": ready_page(settings)},
    )
    # Known from the start with 0: `rate()` does not see the first errors of a series that begins
    # with them. Only the 5xx class, one series for each operation.
    for method, path in operations:
        metrics.count(catalog.HTTP_REQUESTS, 0, method=method, route=path, status_class="5xx")
