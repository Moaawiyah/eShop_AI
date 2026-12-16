"""Helpers for HTTP client tests: fake time, recording policy, mock-transport clients."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx2

from app.integrations.http.client import HttpClient, HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.integrations.http.ssrf import SsrfGuard
from app.platform.outbound_policy import Decision

HOST = "api.example.com"
URL = f"https://{HOST}/v1/items"
PUBLIC_IP = "93.184.216.34"


class FakeTime:
    """Deterministic clock and sleep: sleeping advances the clock and records the delay."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class RecordingPolicy:
    def __init__(self, decision: Decision | None = None) -> None:
        self.decision = decision or Decision.allow()
        self.checks: list[tuple[str, str, int]] = []
        self.records: list[tuple[str, str, int, bool]] = []

    async def check(self, provider: str, operation: str, cost: int = 1) -> Decision:
        self.checks.append((provider, operation, cost))
        return self.decision

    async def record(
        self,
        provider: str,
        operation: str,
        cost: int,
        *,
        success: bool,
        slot: str | None = None,
    ) -> None:
        self.records.append((provider, operation, cost, success))


def fixed_resolver(mapping: dict[str, list[str]] | None = None) -> Callable[..., Any]:
    table = mapping or {}

    async def resolve(host: str, port: int) -> list[str]:
        return table.get(host, [PUBLIC_IP])

    return resolve


class Harness:
    def __init__(self, client: HttpClient, requests: list[httpx2.Request], time: FakeTime) -> None:
        self.client, self.requests, self.time = client, requests, time


def make_harness(
    handler: Callable[[httpx2.Request], Any],
    *,
    policy: RecordingPolicy | None = None,
    hosts: tuple[str, ...] = (HOST, "cdn.example.com", "other.example.org"),
    resolver: Callable[..., Any] | None = None,
    limits: HttpLimits | None = None,
    retry: RetryPolicy | None = None,
    rng: Callable[[], float] = lambda: 0.5,
) -> Harness:
    requests: list[httpx2.Request] = []

    def recording(request: httpx2.Request) -> Any:
        requests.append(request)
        return handler(request)

    time = FakeTime()
    client = HttpClient(
        transport=httpx2.MockTransport(recording),
        guard=SsrfGuard(hosts, resolver=resolver or fixed_resolver()),
        policy=policy or RecordingPolicy(),
        limits=limits or HttpLimits(),
        retry=retry or RetryPolicy(),
        clock=time.clock,
        sleep=time.sleep,
        rng=rng,
    )
    return Harness(client, requests, time)
