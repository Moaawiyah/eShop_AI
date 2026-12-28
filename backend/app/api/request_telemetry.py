"""Metrics and the trace of one HTTP request (SHOP-088).

Labels and span hold the method, the route template and the status, never the path, the query,
headers, the client address or the body. The probes under `/health` are counted but not traced.
"""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, nullcontext

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from starlette.types import Scope

from app.core.telemetry import metrics, tracing
from app.core.telemetry.catalog import (
    HTTP_DURATION,
    HTTP_IN_PROGRESS,
    HTTP_METHODS,
    HTTP_REQUESTS,
    OTHER,
    UNMATCHED_ROUTE,
)

PROBE_PREFIX = "/health/"


Templates = Mapping[str, tuple[str, str]]


def route_templates(app: FastAPI) -> dict[str, tuple[str, str]]:
    """Operation ID -> method and full route template. `scope["route"]` alone knows only the part
    of its own router, and the raw path contains parameter values."""
    paths = get_openapi(title="routes", version="0", routes=app.routes).get("paths", {})
    return {
        operation["operationId"]: (method.upper(), path)
        for path, item in paths.items()
        for method, operation in item.items()
        if isinstance(operation, dict) and "operationId" in operation
    }


def route_of(scope: Scope, templates: Templates) -> str:
    if scope.get("endpoint") is None:
        return UNMATCHED_ROUTE
    operation = getattr(scope.get("route"), "operation_id", None) or ""
    method, path = templates.get(operation, (scope["method"], OTHER))
    # A known path with a method that it does not have (405): otherwise anybody could create a
    # histogram for every combination, until Prometheus refuses the whole answer.
    return path if method == scope["method"] else UNMATCHED_ROUTE


class RequestResult:
    status_code = 500
    aborted = False


@contextmanager
def observed_request(scope: Scope, request_id: str) -> Iterator[RequestResult]:
    result = RequestResult()
    if not metrics.enabled() and not tracing.enabled():
        yield result
        return
    method = scope["method"] if scope["method"] in HTTP_METHODS else OTHER
    started = time.perf_counter()
    metrics.change(HTTP_IN_PROGRESS, 1)
    probe = scope["path"].startswith(PROBE_PREFIX)
    trace = (
        nullcontext(tracing.NO_SPAN)
        if probe
        else tracing.root(method, method=method, correlation_id=request_id)
    )
    try:
        with trace as span:
            try:
                yield result
            finally:
                # A response cut off by an error is an error, whatever its first line said.
                status_class = "5xx" if result.aborted else f"{result.status_code // 100}xx"
                templates = getattr(scope["app"].state, "route_templates", {})
                route = route_of(scope, templates)
                metrics.count(HTTP_REQUESTS, method=method, route=route, status_class=status_class)
                elapsed = time.perf_counter() - started
                metrics.observe(HTTP_DURATION, elapsed, method=method, route=route)
                span.rename(f"{method} {route}")
                span.set(route=route, status=result.status_code)
                if status_class == "5xx":
                    span.fail("aborted" if result.aborted else str(result.status_code))
    finally:
        metrics.change(HTTP_IN_PROGRESS, -1)
