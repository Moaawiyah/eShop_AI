"""Metrics and spans of HTTP requests: templates and classes, never what the client sent."""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import Response, StreamingResponse

from app.api.request_telemetry import route_templates
from app.core.settings import Settings
from app.core.telemetry import metrics, tracing
from app.core.telemetry.catalog import (
    HTTP_DURATION,
    HTTP_IN_PROGRESS,
    HTTP_METHODS,
    HTTP_REQUESTS,
    STATUS_CLASSES,
)
from app.main import create_app
from app.platform.telemetry import PrometheusMetrics
from tests.telemetry_support import KeptSpans, parse, value

pytestmark = pytest.mark.anyio
CANARY = "canary-ada-example"
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[KeptSpans]:
    kept = KeptSpans()
    monkeypatch.setattr("app.bootstrap_telemetry.build_tracer", lambda *_: kept.tracer)
    yield kept
    kept.tracer.close()
    metrics.use(None)
    tracing.use(None)


@pytest.fixture
def observed_app(make_settings: Callable[..., Settings], kept: KeptSpans) -> FastAPI:
    app = create_app(make_settings(app_env="test", metrics_enabled=True, tracing_enabled=True))

    @app.get("/t/late/{name}")
    async def late(name: str) -> None:
        """Not in the map of templates, which was made before."""

    @app.get("/t/boom")
    async def boom() -> None:
        raise RuntimeError(CANARY)

    @app.get("/t/wait")
    async def wait() -> None:
        await asyncio.sleep(0.2)

    return app


@pytest.fixture
async def http(observed_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=observed_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def recorded() -> PrometheusMetrics:
    current: Any = metrics.current()
    assert isinstance(current, PrometheusMetrics)
    return current


def count(route: str, status_class: str, method: str = "GET") -> float:
    labels = {"method": method, "route": route, "status_class": status_class}
    return value(recorded(), HTTP_REQUESTS, **labels)


async def test_no_part_of_the_request_becomes_a_label_or_an_attribute(
    http: httpx.AsyncClient, kept: KeptSpans
) -> None:
    headers = {"X-Test": CANARY, "User-Agent": CANARY, "Cookie": f"a={CANARY}"}
    for path in (f"/{CANARY}", f"/t/late/{CANARY}?q={CANARY}", f"/health/live?q={CANARY}"):
        await http.get(path, headers=headers)
    await http.post(f"/api/v1/auth/sign-in?x={CANARY}", json={"email": CANARY}, headers=headers)
    await http.request("BREW", f"/{CANARY}")
    await http.get("/t/boom")
    assert count("unmatched", "4xx") == 1
    assert count("other", "2xx") == 1
    assert count("/health/live", "2xx") == 1
    assert count("unmatched", "4xx", "other") == 1
    assert CANARY not in recorded().exposition().decode()
    assert CANARY not in kept.dump()


async def test_no_client_can_create_series_without_end(
    observed_app: FastAPI, http: httpx.AsyncClient
) -> None:
    """Every known route with every method and code, then unknown ones: the second part adds
    nothing, and all together stay far below the limit at which Prometheus refuses the answer."""

    @observed_app.api_route("/t/code/{code}", methods=["GET", "POST"])
    async def answer(code: int) -> Response:
        return Response(status_code=code)

    methods = [*sorted(HTTP_METHODS), "BREW"]
    templates = {path for _, path in observed_app.state.route_templates.values()}
    paths = [re.sub(r"\{\w+\}", "1", path) for path in sorted(templates)] + ["/t/code/204", "/x"]
    for path in paths:
        for method in methods:
            await http.request(method, path)
    for code in (200, 302, 404, 503, 799):
        await http.get(f"/t/code/{code}")
    before = parse(recorded().exposition())
    for number in range(100):
        await http.request(f"BREW{number}", f"/{CANARY}/{number}?q={number}")
        await http.get(f"/t/code/{200 + number * 5}")
        await http.get(f"/api/v1/products/{CANARY}-{number}")
    after = parse(recorded().exposition())
    assert len(after) == len(before)
    for name, allowed in {
        "method": HTTP_METHODS | {"other"},
        "status_class": STATUS_CLASSES | {"other"},
        "route": templates | {"unmatched", "other"},
    }.items():
        assert {dict(labels)[name] for _, labels in after if name in dict(labels)} <= allowed
    settings = (ROOT / "monitoring" / "prometheus" / "prometheus.yml").read_text(encoding="utf-8")
    limit = re.search(r"job_name: api\n +sample_limit: (\d+)", settings)
    assert limit is not None
    assert len(after) < int(limit[1]) / 2, len(after)


async def test_a_wrong_method_on_a_known_path_is_unmatched(http: httpx.AsyncClient) -> None:
    """Not `other`: that is a route the map of templates does not know."""
    assert (await http.put("/api/v1/products")).status_code == 405
    await http.request("BREW", "/api/v1/products")
    assert count("unmatched", "4xx", "PUT") == 1
    assert count("unmatched", "4xx", "other") == 1
    assert 'route="other"' not in recorded().exposition().decode()


async def test_a_response_cut_off_after_its_first_line_is_an_error(
    observed_app: FastAPI, http: httpx.AsyncClient, kept: KeptSpans
) -> None:
    @observed_app.get("/t/cut")
    async def cut() -> StreamingResponse:
        async def body() -> AsyncIterator[bytes]:
            yield b"first"
            raise RuntimeError(CANARY)

        return StreamingResponse(body())

    with contextlib.suppress(AssertionError):  # the test transport wants a complete response
        await http.get("/t/cut")
    assert count("other", "5xx") == 1
    assert count("other", "2xx") == 0
    (span,) = kept.finished()
    assert (span.attributes or {})["error.type"] == "aborted"


def test_error_series_of_known_routes_start_at_zero(observed_app: FastAPI) -> None:
    """Without them `rate()` misses the first short burst of errors."""
    text = recorded().exposition().decode()
    lines = [line for line in text.splitlines() if line.startswith(HTTP_REQUESTS.name + "{")]
    assert len(lines) == len(observed_app.state.route_templates)
    assert all('status_class="5xx"' in line and line.endswith(" 0.0") for line in lines)
    assert any('method="POST",route="/api/v1/orders"' in line for line in lines)


async def test_errors_and_durations_are_counted(http: httpx.AsyncClient) -> None:
    await http.get("/t/boom")
    assert count("other", "5xx") == 1
    assert value(recorded(), HTTP_DURATION, "_count", method="GET", route="other") == 1


async def test_requests_in_progress_go_up_and_down(http: httpx.AsyncClient) -> None:
    waiting = [asyncio.create_task(http.get("/t/wait")) for _ in range(3)]
    await asyncio.sleep(0.1)
    assert value(recorded(), HTTP_IN_PROGRESS) == 3
    await asyncio.gather(*waiting)
    assert value(recorded(), HTTP_IN_PROGRESS) == 0


async def test_the_span_has_the_template_and_the_correlation_id(
    http: httpx.AsyncClient, kept: KeptSpans
) -> None:
    response = await http.get("/t/boom", headers={"traceparent": f"00-{'a' * 32}-{'b' * 16}-01"})
    await http.get("/health/live")
    (span,) = kept.finished()  # probes are not traced
    attributes = dict(span.attributes or {})
    assert attributes["eshop.correlation_id"] == response.headers["x-request-id"]
    assert attributes["http.response.status_code"] == 500
    assert attributes["error.type"] == "500"
    assert span.parent is None  # a client cannot choose the trace


def test_every_route_has_its_full_template(observed_app: FastAPI) -> None:
    templates = observed_app.state.route_templates
    assert len(templates) > 90
    assert ("GET", "/api/v1/products/{slug}") in templates.values()
    assert all(path.startswith(("/api/v1/", "/health/")) for _, path in templates.values())
    assert set(templates.items()) <= set(route_templates(observed_app).items())


async def test_the_public_api_does_not_serve_metrics(http: httpx.AsyncClient) -> None:
    for path in ("/metrics", "/api/v1/metrics"):
        assert (await http.get(path)).status_code == 404


def test_off_means_no_overhead_objects(make_settings: Callable[..., Settings]) -> None:
    app = create_app(make_settings(app_env="test"))
    assert not metrics.enabled()
    assert not tracing.enabled()
    assert not hasattr(app.state, "route_templates")


def test_the_native_telemetry_of_fastapi_stays_off(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its log records hold exception messages; a variable would switch the export on."""
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    app = create_app(make_settings(app_env="test"))
    assert not app._native_telemetry.enabled()
