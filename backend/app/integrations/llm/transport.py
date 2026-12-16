"""Transport wrapper for the vendor SDK client: SSRF host check and response size cap.

The SDK builds its own requests, so the shared `HttpClient` cannot be used. This wrapper
re-applies the same rules to every request: `SsrfGuard.check_url` (https, exact host
allow-list, port, no userinfo) before anything is sent, and an abort at the size cap while
streaming the body. Connect-time address pinning comes from `http.transport.build_transport`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx2

from app.integrations.errors import ResponseTooLarge
from app.integrations.http.ssrf import SsrfGuard


class _CappedStream(httpx2.AsyncByteStream):
    def __init__(self, inner: httpx2.AsyncByteStream, cap: int) -> None:
        self._inner = inner
        self._cap = cap

    async def __aiter__(self) -> AsyncIterator[bytes]:
        seen = 0
        async for chunk in self._inner:
            seen += len(chunk)
            if seen > self._cap:
                raise ResponseTooLarge("response exceeds size cap", provider="llm")
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class GuardedLlmTransport(httpx2.AsyncBaseTransport):
    def __init__(
        self, inner: httpx2.AsyncBaseTransport, guard: SsrfGuard, *, max_response_bytes: int
    ) -> None:
        self._inner = inner
        self._guard = guard
        self._cap = max_response_bytes

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self._guard.check_url(str(request.url))  # SsrfBlocked before any bytes are sent
        response = await self._inner.handle_async_request(request)
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > self._cap:
            await response.aclose()
            raise ResponseTooLarge("response exceeds size cap", provider="llm")
        assert isinstance(response.stream, httpx2.AsyncByteStream)  # noqa: S101 - typing aid
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            stream=_CappedStream(response.stream, self._cap),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._inner.aclose()
