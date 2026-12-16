"""Connection pinning: the TCP connect goes to the address the SSRF guard validated.

`GuardedNetworkBackend` wraps a httpcore network backend; its `connect_tcp` resolves and
validates the host again and connects to that IP literal. TLS server-name indication and
certificate verification still use the request host (httpcore passes it to `start_tls`
separately), so https stays correct while DNS rebinding between check and connect is
impossible.

`build_transport` swaps the pool of an `httpx2.AsyncHTTPTransport` for one with the guarded
backend; httpx2 offers no public hook for a custom network backend (documented trade-off,
covered by tests).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import httpcore2
import httpx2

from app.integrations.http.ssrf import SsrfGuard


class GuardedNetworkBackend(httpcore2.AsyncNetworkBackend):
    def __init__(
        self, guard: SsrfGuard, inner: httpcore2.AsyncNetworkBackend | None = None
    ) -> None:
        self._guard = guard
        self._inner = inner or httpcore2.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore2.AsyncNetworkStream:
        addresses = await self._guard.resolve(host, port)
        return await self._inner.connect_tcp(
            str(addresses[0]), port, timeout, local_address, socket_options
        )

    async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore2.AsyncNetworkStream:
        raise OSError("unix sockets are not permitted for outbound integrations")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def build_transport(
    guard: SsrfGuard,
    limits: httpx2.Limits,
    *,
    network_backend: httpcore2.AsyncNetworkBackend | None = None,
) -> httpx2.AsyncHTTPTransport:
    """An https transport that connects only to guard-validated addresses; no proxies."""
    transport = httpx2.AsyncHTTPTransport(limits=limits, trust_env=False)
    transport._pool = httpcore2.AsyncConnectionPool(
        ssl_context=httpx2.create_ssl_context(trust_env=False),
        max_connections=limits.max_connections,
        max_keepalive_connections=limits.max_keepalive_connections,
        keepalive_expiry=limits.keepalive_expiry,
        network_backend=GuardedNetworkBackend(guard, network_backend),
    )
    return transport
