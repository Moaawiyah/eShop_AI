"""The one shared async HTTP client of the application (ADR-0003, FR-PLAT-001).

Built once in the composition root and closed on shutdown. Every request goes through
`HttpClient.request`, which for each attempt (including retries and redirect hops):

1. validates the URL with the SSRF guard (https, exact host allow-list, public addresses),
2. asks the `OutboundPolicy` (Gatekeeper hook) and raises `PolicyDeniedError` WITHOUT
   sending anything when denied,
3. sends with explicit connect/read/total timeouts, streaming the body under a size cap,
4. records usage with the policy and maps failures to the integration error taxonomy.

Redirects are followed manually (at most `max_redirects`, each re-validated). Retries are
bounded, apply only to idempotent methods and transient errors, and honour `Retry-After`.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx2

from app.integrations.errors import (
    InvalidRequest,
    InvalidResponse,
    PolicyDeniedError,
    ResponseTooLarge,
    Timeout,
    Unavailable,
    error_from_status,
)
from app.integrations.http.retry import (
    IDEMPOTENT_METHODS,
    Clock,
    Random,
    RetryPolicy,
    Sleep,
    parse_retry_after,
    retry_call,
)
from app.integrations.http.ssrf import SsrfGuard
from app.platform.outbound_policy import OutboundPolicy

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
# Headers that may follow an explicitly allowed cross-host redirect; credentials never do.
_SAFE_REDIRECT_HEADERS = frozenset({"accept", "accept-language", "user-agent", "content-type"})


@dataclass(frozen=True, slots=True)
class HttpLimits:
    connect_timeout: float = 5.0
    read_timeout: float = 10.0
    total_timeout: float = 30.0
    max_connections: int = 20
    max_keepalive_connections: int = 10
    max_response_bytes: int = 10 * 1024 * 1024
    max_redirects: int = 3


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes
    url: str


class HttpClient:
    def __init__(
        self,
        *,
        transport: httpx2.AsyncBaseTransport,
        guard: SsrfGuard,
        policy: OutboundPolicy,
        limits: HttpLimits = HttpLimits(),
        retry: RetryPolicy = RetryPolicy(),  # noqa: B008
        user_agent: str = "eShop-AI-demo/0.1",
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
        rng: Random | None = None,
    ) -> None:
        self._guard = guard
        self._policy = policy
        self._limits = limits
        self._retry = retry
        self._clock, self._sleep = clock, sleep
        self._rng = rng or random.SystemRandom().random
        self._client = httpx2.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            # identity only: the size cap is applied to raw bytes (no decompression bombs)
            headers={"User-Agent": user_agent, "Accept-Encoding": "identity"},
            timeout=httpx2.Timeout(
                limits.total_timeout, connect=limits.connect_timeout, read=limits.read_timeout
            ),
        )

    @property
    def closed(self) -> bool:
        return self._client.is_closed

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        provider: str,
        operation: str,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json: object | None = None,
        cost: int = 1,
        follow_cross_host_redirects: bool = False,
    ) -> HttpResponse:
        """Perform one logical call; raises an `IntegrationError` subclass on any failure.

        Redirects to another host are refused unless `follow_cross_host_redirects` is set;
        then only a short allow-list of non-credential headers is forwarded."""
        method = method.upper()

        async def attempt() -> HttpResponse:
            return await self._follow(
                provider,
                operation,
                method,
                url,
                headers,
                params,
                json,
                cost,
                follow_cross_host_redirects,
            )

        return await retry_call(
            attempt,
            self._retry,
            idempotent=method in IDEMPOTENT_METHODS,
            clock=self._clock,
            sleep=self._sleep,
            rng=self._rng,
        )

    async def _follow(
        self,
        provider: str,
        operation: str,
        method: str,
        url: str,
        headers: Mapping[str, str] | None,
        params: Mapping[str, str] | None,
        json: object | None,
        cost: int,
        cross_host: bool,
    ) -> HttpResponse:
        hops = 0
        origin_host = self._guard.check_url(url)[0]
        send_headers = dict(headers or {})
        while True:
            response = await self._send_once(
                provider, operation, method, url, send_headers, params, json, cost
            )
            location = response.headers.get("location")
            if response.status not in REDIRECT_STATUSES or location is None:
                return self._finish(provider, operation, response)
            hops += 1
            if hops > self._limits.max_redirects:
                raise InvalidRequest("too many redirects", provider=provider, operation=operation)
            url = urljoin(url, location)
            params = None
            if response.status in (301, 302, 303) and method not in ("GET", "HEAD"):
                method, json = "GET", None
            if self._guard.check_url(url)[0] != origin_host:
                if not cross_host:
                    raise PolicyDeniedError(
                        "cross-host redirect refused",
                        provider=provider,
                        operation=operation,
                        reason="cross_host_redirect",
                    )
                send_headers = {
                    k: v for k, v in send_headers.items() if k.lower() in _SAFE_REDIRECT_HEADERS
                }

    def _finish(self, provider: str, operation: str, response: HttpResponse) -> HttpResponse:
        if 200 <= response.status < 400:
            return response
        retry_after = parse_retry_after(response.headers.get("retry-after"))
        raise error_from_status(
            response.status, provider=provider, operation=operation, retry_after=retry_after
        )

    async def _send_once(
        self,
        provider: str,
        operation: str,
        method: str,
        url: str,
        headers: Mapping[str, str],
        params: Mapping[str, str] | None,
        json: object | None,
        cost: int,
    ) -> HttpResponse:
        ids = {"provider": provider, "operation": operation}
        host, port = self._guard.check_url(url)  # no DNS yet: a denied call looks nothing up
        decision = await self._policy.check(provider, operation, cost)
        if not decision.allowed:
            raise PolicyDeniedError(
                f"{provider}.{operation} denied: {decision.reason}",
                reason=decision.reason,
                retry_after=decision.retry_after_seconds,
                fallback=decision.fallback,
                **ids,
            )
        success = False
        try:
            async with asyncio.timeout(self._limits.total_timeout):
                await self._guard.resolve(host, port)  # re-checked at connect (pinning)
                request = self._client.build_request(
                    method, url, headers=headers, params=params, json=json
                )
                response = await self._read(request, ids)
            success = response.status < 500 and response.status != 429
            return response
        except TimeoutError:
            raise Timeout("request timed out", provider=provider, operation=operation) from None
        except httpx2.TimeoutException:
            raise Timeout("request timed out", provider=provider, operation=operation) from None
        except httpx2.RequestError:
            raise Unavailable("request failed", provider=provider, operation=operation) from None
        finally:
            if decision.slot is None:  # policies without slot tracking
                await self._policy.record(provider, operation, cost, success=success)
            else:
                await self._policy.record(
                    provider, operation, cost, success=success, slot=decision.slot
                )

    async def _read(self, request: httpx2.Request, ids: dict[str, str]) -> HttpResponse:
        cap = self._limits.max_response_bytes
        response = await self._client.send(request, stream=True)
        try:
            encoding = response.headers.get("content-encoding", "identity").strip().lower()
            if encoding not in ("", "identity"):
                raise InvalidResponse("unexpected content encoding", **ids)
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > cap:
                raise ResponseTooLarge("response exceeds size cap", **ids)
            chunks: list[bytes] = []
            size = 0
            # In-memory responses (mock transports) are already buffered; real ones stream.
            source = [response.content] if response.is_stream_consumed else response.aiter_raw()
            async for chunk in _aiter(source):
                size += len(chunk)
                if size > cap:
                    raise ResponseTooLarge("response exceeds size cap", **ids)
                chunks.append(chunk)
        finally:
            await response.aclose()
        return HttpResponse(
            response.status_code, dict(response.headers), b"".join(chunks), str(request.url)
        )


async def _aiter(source: list[bytes] | AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    if isinstance(source, list):
        for chunk in source:
            yield chunk
    else:
        async for chunk in source:
            yield chunk
