"""No outbound network in the backend suite (NFR-TST-002, AC-049).

Registered through `pytest_plugins` in `tests/conftest.py`. An autouse fixture replaces
`socket.socket.connect`, `connect_ex` and `socket.getaddrinfo` so that:

* Unix sockets (asyncio's self-pipe, ...) are always allowed;
* TCP to the configured PostgreSQL and Redis endpoints is allowed (integration tests);
* TCP to loopback is allowed only for tests marked `@pytest.mark.loopback`;
* everything else raises `OutboundNetworkBlocked`.

Limit: libpq (psycopg) connects from C and is not intercepted; it only ever targets the
configured test database.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable, Iterator
from functools import cache
from typing import Any

import pytest

from app.core.settings import REPOSITORY_ENV_FILE, Settings

LOOPBACK_NAMES = frozenset({"localhost", "localhost.localdomain"})


class OutboundNetworkBlocked(RuntimeError):  # noqa: N818 - reads better as a state
    """A test tried to reach the network; use a mock transport or `@pytest.mark.loopback`."""


def _is_loopback(host: str) -> bool:
    if host.lower() in LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@cache
def configured_endpoints() -> tuple[frozenset[tuple[str, int]], frozenset[str]]:
    """(host, port) pairs of the test PostgreSQL and Redis, read before test isolation."""
    env_file = REPOSITORY_ENV_FILE if REPOSITORY_ENV_FILE.exists() else None
    settings = Settings(_env_file=env_file)
    pairs = {
        (settings.postgres_host, settings.postgres_port),
        (settings.redis_host, settings.redis_port),
    }
    return frozenset(pairs), frozenset(host for host, _ in pairs)


def _endpoint_allowed(host: str, port: int, loopback_ok: bool) -> bool:
    if loopback_ok and _is_loopback(host):
        return True
    for allowed_host, allowed_port in configured_endpoints()[0]:
        if port == allowed_port and (
            host == allowed_host or (_is_loopback(host) and _is_loopback(allowed_host))
        ):
            return True
    return False


@pytest.fixture(autouse=True)
def block_outbound_network(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    if os.environ.get("ALLOW_TEST_NETWORK") == "1":  # explicit developer escape hatch
        yield
        return
    configured_endpoints()  # compute while the environment is still intact
    loopback_ok = request.node.get_closest_marker("loopback") is not None
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def check(sock: socket.socket, address: Any) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and not _endpoint_allowed(
            str(address[0]), int(address[1]), loopback_ok
        ):
            raise OutboundNetworkBlocked(
                f"outbound connection to {address[0]}:{address[1]} blocked"
            )

    def guarded(real: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(self: socket.socket, address: Any) -> Any:
            check(self, address)
            return real(self, address)

        return wrapper

    def getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any) -> Any:
        name = host.decode() if isinstance(host, bytes) else host
        if name is not None and not _is_loopback(name) and name not in configured_endpoints()[1]:
            try:
                ipaddress.ip_address(name)
            except ValueError:
                raise OutboundNetworkBlocked(f"DNS lookup for {name} blocked") from None
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded(real_connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded(real_connect_ex))
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
