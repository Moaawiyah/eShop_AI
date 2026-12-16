"""Failure-mode data for SHOP-060 (circuit breaker decision), from the local fixture server.

The `flaky` scenario is a deterministic cycle over server requests: request 1 -> 503,
2 -> ok, 3 -> slow (read timeout), 4 -> ok, repeating (50% of requests fail, 25% 5xx and
25% timeouts). The test runs a fixed workload through the real client with the default
retry policy (3 attempts) and records how many logical calls the existing retry layer
recovers. The failure pattern is synthetic, so the numbers describe the machinery, not a
real provider.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx2
import pytest
from fixture_server import FixtureServer

from app.integrations.errors import IntegrationError
from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import build_transport
from app.integrations.product_data.external import MemoryResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from tests.integrations.support import RecordingPolicy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]
OPERATIONS = 12  # logical `fetch_prices` calls, 3 pages each
PAGES = 3


@pytest.fixture
async def flaky() -> AsyncIterator[tuple[FixtureProductSource, FixtureServer, list[float]]]:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    with FixtureServer(slow_seconds=0.3) as server:
        guard = SsrfGuard(["127.0.0.1"], allow_loopback_http=True, loopback_ports=[server.port])
        client = HttpClient(
            transport=build_transport(guard, httpx2.Limits(max_keepalive_connections=0)),
            guard=guard,
            policy=RecordingPolicy(),
            limits=HttpLimits(read_timeout=0.1, total_timeout=2.0),
            retry=RetryPolicy(max_attempts=3, base_delay_seconds=0.0),
            sleep=fake_sleep,
        )
        source = FixtureProductSource(
            http=client,
            cache=MemoryResponseCache(ttl_seconds=0),
            base_url=f"{server.base_url}/s/flaky",
        )
        yield source, server, sleeps
        await client.aclose()


async def test_retry_layer_absorbs_a_50_percent_transient_failure_rate(
    flaky: tuple[FixtureProductSource, FixtureServer, list[float]],
) -> None:
    source, server, _ = flaky
    failed = 0
    for _ in range(OPERATIONS):
        try:
            await source.fetch_prices()
        except IntegrationError:
            failed += 1
    requests = server.counts["flaky"]
    errors_5xx, timeouts = (requests + 3) // 4, (requests + 1) // 4  # cycle positions 1 and 3
    print(  # noqa: T201 - recorded in the PR description for SHOP-060
        f"flaky: logical_calls={OPERATIONS * PAGES} failed_after_retries={failed} "
        f"server_requests={requests} http_503={errors_5xx} timeouts={timeouts}"
    )
    assert failed == 0  # bounded retries recover every logical call at this failure rate
    assert (errors_5xx, timeouts) == (OPERATIONS * PAGES // 2, OPERATIONS * PAGES // 2)
    assert requests == OPERATIONS * PAGES * 2  # every logical call costs exactly one retry
