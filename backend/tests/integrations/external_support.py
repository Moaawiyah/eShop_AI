"""Helpers for external-source tests: recorded-fixture transport, builders, local server."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2

from app.integrations.http.client import HttpLimits
from app.integrations.product_data.external import MemoryResponseCache, ResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from tests.fixtures import fixture_bytes
from tests.integrations.support import HOST, Harness, RecordingPolicy, make_harness

BASE_URL = f"https://{HOST}"
JSON_HEADERS = {"content-type": "application/json"}
CURSORS = {"": 1, "p2": 2, "p4": 3}


def recorded(kind: str, cursor: str | None) -> bytes:
    return fixture_bytes("external_source", f"{kind}_page{CURSORS[cursor or '']}.json")


def recorded_handler(request: httpx2.Request) -> httpx2.Response:
    """Serves the recorded pages exactly like the fixture server (no network)."""
    kind = request.url.path.rsplit("/", 1)[1]
    cursor = request.url.params.get("cursor")
    return httpx2.Response(200, content=recorded(kind, cursor), headers=JSON_HEADERS)


def json_response(payload: Any, status: int = 200, **headers: str) -> httpx2.Response:
    return httpx2.Response(
        status, content=json.dumps(payload).encode(), headers={**JSON_HEADERS, **headers}
    )


def make_source(
    handler: Callable[[httpx2.Request], Any] = recorded_handler,
    *,
    cache: ResponseCache | None = None,
    policy: RecordingPolicy | None = None,
    base_url: str = BASE_URL,
    limits: HttpLimits | None = None,
    **options: Any,
) -> tuple[FixtureProductSource, Harness]:
    harness = make_harness(handler, policy=policy, limits=limits)
    source = FixtureProductSource(
        http=harness.client,
        cache=cache or MemoryResponseCache(ttl_seconds=0),
        base_url=base_url,
        **options,
    )
    return source, harness
