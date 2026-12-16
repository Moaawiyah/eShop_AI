"""Shared HTTP client behaviour with the httpx2 mock transport (no sockets)."""

from __future__ import annotations

import asyncio

import httpx2
import pytest

from app.integrations.errors import (
    AuthenticationFailed,
    InvalidRequest,
    InvalidResponse,
    NotFound,
    PolicyDeniedError,
    RateLimited,
    ResponseTooLarge,
    SsrfBlocked,
    Timeout,
    Unavailable,
)
from app.integrations.http.client import HttpLimits
from app.integrations.http.retry import RetryPolicy
from app.platform.outbound_policy import Decision
from tests.integrations.support import URL, RecordingPolicy, make_harness

pytestmark = pytest.mark.anyio


def ok(_: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, json={"ok": True})


async def test_success_returns_body_and_records_usage() -> None:
    policy = RecordingPolicy()
    h = make_harness(ok, policy=policy)
    response = await h.client.request("acme", "list", "GET", URL, params={"q": "a"}, cost=2)
    assert response.status == 200
    assert response.body == b'{"ok":true}'
    assert h.requests[0].url.params["q"] == "a"
    assert h.requests[0].headers["user-agent"] == "eShop-AI-demo/0.1"
    assert policy.checks == [("acme", "list", 2)]
    assert policy.records == [("acme", "list", 2, True)]


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, AuthenticationFailed),
        (403, AuthenticationFailed),
        (404, NotFound),
        (400, InvalidRequest),
    ],
)
async def test_permanent_statuses_are_not_retried(status: int, error: type[Exception]) -> None:
    h = make_harness(lambda _: httpx2.Response(status))
    with pytest.raises(error):
        await h.client.request("acme", "list", "GET", URL)
    assert len(h.requests) == 1


@pytest.mark.parametrize(
    ("status", "error"),
    [(500, Unavailable), (503, Unavailable), (429, RateLimited), (408, Timeout)],
)
async def test_transient_statuses_are_retried_up_to_the_bound(
    status: int, error: type[Exception]
) -> None:
    h = make_harness(lambda _: httpx2.Response(status), retry=RetryPolicy(max_attempts=3))
    with pytest.raises(error):
        await h.client.request("acme", "list", "GET", URL)
    assert len(h.requests) == 3
    assert len(h.time.sleeps) == 2


async def test_retry_succeeds_after_transient_failure() -> None:
    answers = iter([httpx2.Response(503), httpx2.Response(200, text="done")])
    h = make_harness(lambda _: next(answers))
    assert (await h.client.request("acme", "list", "GET", URL)).body == b"done"
    assert len(h.requests) == 2


async def test_retry_after_header_sets_the_delay() -> None:
    answers = iter([httpx2.Response(429, headers={"Retry-After": "7"}), httpx2.Response(200)])
    h = make_harness(lambda _: next(answers), rng=lambda: 0.0)
    await h.client.request("acme", "list", "GET", URL)
    assert h.time.sleeps == [7.0]


async def test_retry_after_is_capped() -> None:
    answers = iter([httpx2.Response(503, headers={"Retry-After": "86400"}), httpx2.Response(200)])
    h = make_harness(lambda _: next(answers), retry=RetryPolicy(max_retry_after_seconds=9))
    await h.client.request("acme", "list", "GET", URL)
    assert h.time.sleeps == [9.0]


async def test_post_is_never_retried() -> None:
    h = make_harness(lambda _: httpx2.Response(503))
    with pytest.raises(Unavailable):
        await h.client.request("acme", "create", "POST", URL, json={"a": 1})
    assert len(h.requests) == 1


async def test_transport_timeout_maps_to_timeout_error_and_retries() -> None:
    def boom(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("slow")

    h = make_harness(boom)
    with pytest.raises(Timeout):
        await h.client.request("acme", "list", "GET", URL)
    assert len(h.requests) == 3


async def test_connection_failure_maps_to_unavailable() -> None:
    def boom(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    h = make_harness(boom, retry=RetryPolicy(max_attempts=1))
    with pytest.raises(Unavailable) as caught:
        await h.client.request("acme", "list", "GET", URL)
    assert "refused" not in str(caught.value)


async def test_total_timeout_is_enforced() -> None:
    async def slow(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(5)
        return httpx2.Response(200)

    h = make_harness(slow, limits=HttpLimits(total_timeout=0.05), retry=RetryPolicy(max_attempts=1))
    with pytest.raises(Timeout):
        await h.client.request("acme", "list", "GET", URL)


async def test_response_size_cap_streamed() -> None:
    h = make_harness(
        lambda _: httpx2.Response(200, content=b"x" * 5000),
        limits=HttpLimits(max_response_bytes=1000),
    )
    with pytest.raises(ResponseTooLarge):
        await h.client.request("acme", "list", "GET", URL)
    assert len(h.requests) == 1  # permanent: not retried


async def test_declared_content_length_over_cap_is_rejected() -> None:
    h = make_harness(
        lambda _: httpx2.Response(200, headers={"content-length": "999999"}, content=b"x"),
        limits=HttpLimits(max_response_bytes=1000),
    )
    with pytest.raises(ResponseTooLarge):
        await h.client.request("acme", "list", "GET", URL)


async def test_policy_deny_makes_zero_requests() -> None:
    policy = RecordingPolicy(
        Decision.deny("quota_exhausted", retry_after_seconds=60, fallback="cache")
    )
    h = make_harness(ok, policy=policy)
    with pytest.raises(PolicyDeniedError) as caught:
        await h.client.request("acme", "list", "GET", URL)
    assert h.requests == []
    assert (caught.value.reason, caught.value.retry_after, caught.value.fallback) == (
        "quota_exhausted",
        60,
        "cache",
    )
    assert policy.records == []  # nothing was attempted


async def test_redirect_is_followed_and_revalidated() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "api.example.com":
            return httpx2.Response(302, headers={"Location": "https://cdn.example.com/file"})
        return httpx2.Response(200, text="file")

    h = make_harness(handler)
    response = await h.client.request(
        "acme",
        "get",
        "GET",
        URL,
        headers={"Authorization": "Bearer t", "X-Api-Key": "k", "Accept": "application/json"},
        follow_cross_host_redirects=True,
    )
    assert response.body == b"file"
    assert [r.url.host for r in h.requests] == ["api.example.com", "cdn.example.com"]
    forwarded = h.requests[1].headers
    assert "authorization" not in forwarded
    assert "x-api-key" not in forwarded  # custom credential headers are never forwarded
    assert forwarded["accept"] == "application/json"


async def test_cross_host_redirect_is_refused_by_default() -> None:
    h = make_harness(
        lambda _: httpx2.Response(302, headers={"Location": "https://cdn.example.com/f"})
    )
    with pytest.raises(PolicyDeniedError) as caught:
        await h.client.request("acme", "get", "GET", URL, headers={"X-Api-Key": "k"})
    assert caught.value.reason == "cross_host_redirect"
    assert len(h.requests) == 1


async def test_same_host_redirect_keeps_headers() -> None:
    answers = iter([httpx2.Response(302, headers={"Location": "/next"}), httpx2.Response(200)])
    h = make_harness(lambda _: next(answers))
    await h.client.request("acme", "get", "GET", URL, headers={"X-Api-Key": "k"})
    assert h.requests[1].headers["x-api-key"] == "k"


async def test_requests_ask_for_identity_encoding() -> None:
    h = make_harness(ok)
    await h.client.request("acme", "get", "GET", URL)
    assert h.requests[0].headers["accept-encoding"] == "identity"


async def test_gzip_bomb_is_rejected_without_decompression() -> None:
    import gzip

    bomb = gzip.compress(b"\0" * 50_000_000)
    assert len(bomb) < 100_000
    h = make_harness(
        lambda _: httpx2.Response(200, headers={"content-encoding": "gzip"}, content=bomb),
        limits=HttpLimits(max_response_bytes=1000),
    )
    with pytest.raises(InvalidResponse):
        await h.client.request("acme", "get", "GET", URL)
    assert len(h.requests) == 1


@pytest.mark.parametrize(
    "target",
    [
        "http://cdn.example.com/x",
        "https://evil.example.net/x",
        "https://10.0.0.5/x",
        "https://cdn.example.com@evil.net/x",
    ],
)
async def test_redirect_to_disallowed_target_is_blocked(target: str) -> None:
    h = make_harness(lambda _: httpx2.Response(302, headers={"Location": target}))
    with pytest.raises(SsrfBlocked):
        await h.client.request("acme", "get", "GET", URL)
    assert len(h.requests) == 1


async def test_redirect_to_host_resolving_private_is_blocked() -> None:
    from tests.integrations.support import fixed_resolver

    h = make_harness(
        lambda _: httpx2.Response(302, headers={"Location": "https://cdn.example.com/x"}),
        resolver=fixed_resolver({"cdn.example.com": ["10.1.2.3"]}),
    )
    with pytest.raises(SsrfBlocked):
        await h.client.request("acme", "get", "GET", URL, follow_cross_host_redirects=True)
    assert len(h.requests) == 1


async def test_redirect_loop_is_bounded() -> None:
    h = make_harness(
        lambda _: httpx2.Response(302, headers={"Location": URL}),
        limits=HttpLimits(max_redirects=3),
    )
    with pytest.raises(InvalidRequest):
        await h.client.request("acme", "get", "GET", URL)
    assert len(h.requests) == 4


async def test_post_redirect_303_becomes_get_without_body() -> None:
    answers = iter([httpx2.Response(303, headers={"Location": "/done"}), httpx2.Response(200)])
    h = make_harness(lambda _: next(answers))
    await h.client.request("acme", "create", "POST", URL, json={"a": 1})
    assert h.requests[1].method == "GET"
    assert h.requests[1].content == b""


class _Chunks(httpx2.AsyncByteStream):
    def __init__(self, count: int) -> None:
        self.sent = 0
        self._count = count

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        for _ in range(self._count):
            self.sent += 1
            yield b"x" * 400


async def test_streamed_body_stops_reading_at_the_cap() -> None:
    stream = _Chunks(1000)
    h = make_harness(
        lambda _: httpx2.Response(200, stream=stream), limits=HttpLimits(max_response_bytes=1000)
    )
    with pytest.raises(ResponseTooLarge):
        await h.client.request("acme", "get", "GET", URL)
    assert stream.sent == 3  # never read past the first chunk that crossed the cap


async def test_streamed_body_under_the_cap_is_returned() -> None:
    h = make_harness(lambda _: httpx2.Response(200, stream=_Chunks(2)))
    assert len((await h.client.request("acme", "get", "GET", URL)).body) == 800
