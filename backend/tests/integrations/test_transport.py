"""Connection pinning: the TCP connect uses the validated address, not a fresh DNS answer."""

from __future__ import annotations

from typing import Any

import httpcore2
import httpx2
import pytest

from app.integrations.errors import SsrfBlocked
from app.integrations.http.ssrf import SsrfGuard
from app.integrations.http.transport import GuardedNetworkBackend, build_transport
from tests.integrations.support import HOST, PUBLIC_IP, fixed_resolver

pytestmark = pytest.mark.anyio


class RecordingBackend(httpcore2.AsyncNetworkBackend):
    def __init__(self) -> None:
        self.connected: list[tuple[str, int]] = []

    async def connect_tcp(self, host: str, port: int, *args: Any, **kwargs: Any) -> Any:
        self.connected.append((host, port))
        raise httpcore2.ConnectError("stop here")  # no socket is ever opened

    async def sleep(self, seconds: float) -> None:
        return None


async def test_connects_to_the_validated_ip_not_the_hostname() -> None:
    inner = RecordingBackend()
    backend = GuardedNetworkBackend(SsrfGuard([HOST], resolver=fixed_resolver()), inner)
    with pytest.raises(httpcore2.ConnectError, match="stop here"):
        await backend.connect_tcp(HOST, 443)
    assert inner.connected == [(PUBLIC_IP, 443)]


async def test_rebinding_to_private_address_is_refused_at_connect() -> None:
    inner = RecordingBackend()
    guard = SsrfGuard([HOST], resolver=fixed_resolver({HOST: ["169.254.169.254"]}))
    with pytest.raises(SsrfBlocked):
        await GuardedNetworkBackend(guard, inner).connect_tcp(HOST, 443)
    assert inner.connected == []


async def test_unix_sockets_are_refused() -> None:
    backend = GuardedNetworkBackend(SsrfGuard([HOST]), RecordingBackend())
    with pytest.raises(OSError, match="unix sockets"):
        await backend.connect_unix_socket("/var/run/docker.sock")


async def test_built_transport_routes_through_the_guarded_backend() -> None:
    inner = RecordingBackend()
    guard = SsrfGuard([HOST], resolver=fixed_resolver())
    transport = build_transport(guard, httpx2.Limits(), network_backend=inner)
    async with httpx2.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx2.TransportError):
            await client.get(f"https://{HOST}/x")
    assert inner.connected == [(PUBLIC_IP, 443)]
    assert await backend_sleep_ok()


async def test_the_transport_really_uses_the_guarded_pool() -> None:
    """httpx2 has no public hook, so `_pool` is replaced: an upgrade that stops using that
    attribute must fail here instead of silently bypassing the SSRF connect guard."""
    import inspect

    from httpx2._transports import default

    guard = SsrfGuard([HOST], resolver=fixed_resolver())
    transport = build_transport(guard, httpx2.Limits())
    pool = transport._pool  # noqa: SLF001
    assert isinstance(pool, httpcore2.AsyncConnectionPool)
    assert isinstance(pool._network_backend, GuardedNetworkBackend)  # noqa: SLF001
    source = inspect.getsource(default.AsyncHTTPTransport.handle_async_request)
    assert "self._pool" in source  # requests are sent through the attribute we replaced
    await transport.aclose()


async def backend_sleep_ok() -> bool:
    await GuardedNetworkBackend(SsrfGuard([]), RecordingBackend()).sleep(0)
    return True
