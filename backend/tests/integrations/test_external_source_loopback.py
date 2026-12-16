"""The fixture source against the real local fixture server (loopback only, SHOP-058).

Marked `loopback`: the no-network fixture allows 127.0.0.1 for these tests only. The HTTP
client uses the production transport and SSRF guard with the explicit loopback opt-in; no
retry delay is slept (fake sleep) so the suite stays fast.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx2
import pytest
from fixture_server import FixtureServer

from app.integrations.errors import (
    InvalidResponse,
    PolicyDeniedError,
    RateLimited,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
    Unavailable,
)
from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import build_transport
from app.integrations.product_data.external import MemoryResponseCache
from app.integrations.product_data.fixture_source import FixtureProductSource
from app.platform.outbound_policy import Decision
from tests.integrations.external_support import make_source
from tests.integrations.support import RecordingPolicy

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]


@dataclass
class Rig:
    server: FixtureServer
    sleeps: list[float] = field(default_factory=list)
    clients: list[HttpClient] = field(default_factory=list)

    def source(
        self,
        scenario: str = "",
        *,
        loopback: bool = True,
        limits: HttpLimits | None = None,
        attempts: int = 3,
        policy: RecordingPolicy | None = None,
        **options: object,
    ) -> FixtureProductSource:
        guard = SsrfGuard(
            ["127.0.0.1"], allow_loopback_http=loopback, loopback_ports=[self.server.port]
        )
        pool = httpx2.Limits(max_connections=5, max_keepalive_connections=0)

        async def fake_sleep(seconds: float) -> None:
            self.sleeps.append(seconds)

        client = HttpClient(
            transport=build_transport(guard, pool),
            guard=guard,
            policy=policy or RecordingPolicy(),
            limits=limits or HttpLimits(read_timeout=2.0, total_timeout=5.0),
            retry=RetryPolicy(max_attempts=attempts, base_delay_seconds=0.0),
            sleep=fake_sleep,
        )
        self.clients.append(client)
        prefix = f"/s/{scenario}" if scenario else ""
        return FixtureProductSource(
            http=client,
            cache=MemoryResponseCache(ttl_seconds=0),
            base_url=self.server.base_url + prefix,
            **options,  # type: ignore[arg-type]
        )


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    with FixtureServer(slow_seconds=0.5) as server:
        rig = Rig(server)
        yield rig
        for client in rig.clients:
            await client.aclose()


async def test_live_responses_match_the_recorded_fixtures(rig: Rig) -> None:
    recorded_source, _ = make_source()
    live = rig.source()
    assert await live.fetch_products() == await recorded_source.fetch_products()
    assert await live.fetch_prices() == await recorded_source.fetch_prices()


async def test_429_with_retry_after_is_honoured_over_real_http(rig: Rig) -> None:
    assert len(await rig.source("rate-limit-once").fetch_products()) == 5
    assert rig.sleeps[0] >= 1.0
    assert rig.server.counts["rate-limit-once"] == 4  # 1 rejected + 3 pages


async def test_persistent_429_is_surfaced_transient_with_a_bounded_retry_after(rig: Rig) -> None:
    source = rig.source("rate-limit-always", max_retry_after_seconds=60.0)
    with pytest.raises(RateLimited) as error:
        await source.fetch_products()
    assert error.value.retry_after == 60.0
    # Retry-After (120 s) exceeds the client's total retry budget: no wait, no hammering.
    assert rig.server.counts["rate-limit-always"] == 1
    assert rig.sleeps == []


async def test_5xx_is_retried_then_surfaced_as_unavailable(rig: Rig) -> None:
    assert len(await rig.source("error-once").fetch_products()) == 5
    with pytest.raises(Unavailable):
        await rig.source("error-always").fetch_products()
    assert rig.server.counts["error-always"] == 3


async def test_slow_response_times_out(rig: Rig) -> None:
    source = rig.source("slow", limits=HttpLimits(read_timeout=0.1, total_timeout=1.0), attempts=1)
    with pytest.raises(Timeout):
        await source.fetch_products()


@pytest.mark.parametrize(
    ("scenario", "error"),
    [
        ("malformed", InvalidResponse),
        ("wrong-shape", InvalidResponse),
        ("float-price", InvalidResponse),
        ("wrong-content-type", InvalidResponse),
        ("cursor-loop", InvalidResponse),
        ("oversized", ResponseTooLarge),
        ("redirect-metadata", PolicyDeniedError),
    ],
)
async def test_hostile_responses_are_rejected(
    rig: Rig, scenario: str, error: type[Exception]
) -> None:
    with pytest.raises(error):
        await rig.source(scenario).fetch_products()


async def test_loopback_http_needs_the_explicit_opt_in(rig: Rig) -> None:
    with pytest.raises(SsrfBlocked):
        await rig.source(loopback=False).fetch_products()
    assert sum(rig.server.counts.values()) == 0  # nothing reached the server


async def test_denying_policy_sends_nothing_to_the_server(rig: Rig) -> None:
    policy = RecordingPolicy(Decision.deny("external_sources_disabled"))
    with pytest.raises(PolicyDeniedError):
        await rig.source(policy=policy).fetch_products()
    assert sum(rig.server.counts.values()) == 0


def test_the_fixture_server_refuses_non_loopback_binding() -> None:
    with pytest.raises(ValueError, match=r"127\.0\.0\.1"):
        FixtureServer(host="0.0.0.0")  # noqa: S104 - proves the refusal

