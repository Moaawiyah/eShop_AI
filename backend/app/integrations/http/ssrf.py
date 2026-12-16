"""SSRF guard (NFR-SEC-017, ADR-0018, SECURITY T-09).

Rules, applied to the first request and to every redirect hop:

1. https only (`allow_loopback_http` lets tests use a local fixture server over http, and only
   on the explicit `loopback_ports`, so Redis/PostgreSQL/SMTP ports on the host stay unreachable).
2. No credentials in the URL; only the default port or an explicitly allowed port.
3. The host must exactly match the allow-list (empty list = nothing allowed).
4. Every address the host resolves to must be public: loopback, private, link-local,
   CGNAT, multicast, reserved, unspecified, NAT64/6to4/Teredo and cloud metadata
   ranges are refused, and IPv4-mapped IPv6 is judged by its IPv4 part.
5. The connection is made to the validated address (see `transport.py`), so a DNS
   answer that changes between the check and the connect cannot redirect the request.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from app.integrations.errors import SsrfBlocked

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]

_EXTRA_BLOCKED = tuple(
    ipaddress.ip_network(net)
    for net in (
        "100.64.0.0/10",  # CGNAT (also not global, listed for clarity)
        "169.254.0.0/16",  # link-local incl. cloud metadata 169.254.169.254
        "fd00::/8",  # unique-local incl. fd00:ec2::254 metadata
        "fe80::/10",
        "64:ff9b::/96",  # NAT64
        "64:ff9b:1::/48",
        "2002::/16",  # 6to4
        "2001::/32",  # Teredo
        "192.0.0.0/24",
        "198.18.0.0/15",
        "240.0.0.0/4",
    )
)


def is_blocked_address(address: IPAddress, *, allow_loopback: bool = False) -> bool:
    """True when the address must never be contacted."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_loopback:
        return not allow_loopback
    if address.is_multicast or address.is_unspecified or address.is_reserved:
        return True
    if not address.is_global or address.is_private or address.is_link_local:
        return True
    return any(address in net for net in _EXTRA_BLOCKED if net.version == address.version)


async def system_resolver(host: str, port: int) -> list[str]:
    """Resolve with the OS resolver on a worker thread (never blocks the event loop)."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


class SsrfGuard:
    def __init__(
        self,
        allowed_hosts: Iterable[str],
        *,
        resolver: Resolver = system_resolver,
        allowed_ports: Iterable[int] = (443,),
        allow_loopback_http: bool = False,
        loopback_ports: Iterable[int] = (),
    ) -> None:
        self._hosts = frozenset(h.strip().lower().rstrip(".") for h in allowed_hosts if h.strip())
        self._resolver = resolver
        self._ports = frozenset(allowed_ports)
        self._loopback_http = allow_loopback_http
        self._loopback_ports = frozenset(loopback_ports)

    def check_url(self, url: str) -> tuple[str, int]:
        """Validate scheme, credentials, host allow-list and port; return (host, port)."""
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError:
            raise SsrfBlocked("malformed URL", reason="malformed_url") from None
        scheme = parts.scheme.lower()
        if scheme != "https" and not (self._loopback_http and scheme == "http"):
            raise SsrfBlocked("only https is allowed", reason="scheme_not_allowed")
        if parts.username is not None or parts.password is not None:
            raise SsrfBlocked("credentials in URL are not allowed", reason="userinfo")
        host = (parts.hostname or "").lower().rstrip(".")
        if not host or host not in self._hosts:
            raise SsrfBlocked("host is not on the allow-list", reason="host_not_allowed")
        port = port or (443 if scheme == "https" else 80)
        allowed = self._loopback_ports if scheme == "http" else self._ports
        if port not in allowed:
            raise SsrfBlocked("port is not allowed", reason="port_not_allowed")
        return host, port

    async def resolve(self, host: str, port: int) -> list[IPAddress]:
        """Resolve `host` and require every answer to be a permitted address."""
        try:
            literal = [ipaddress.ip_address(host.strip("[]"))]
        except ValueError:
            try:
                literal = [ipaddress.ip_address(a) for a in await self._resolver(host, port)]
            except OSError:
                raise SsrfBlocked("host did not resolve", reason="dns_failure") from None
        if not literal:
            raise SsrfBlocked("host did not resolve", reason="dns_failure")
        for address in literal:
            if is_blocked_address(address, allow_loopback=self._loopback_http):
                raise SsrfBlocked("host resolves to a blocked address", reason="blocked_address")
        return literal

    async def validate(self, url: str) -> tuple[str, int, list[IPAddress]]:
        host, port = self.check_url(url)
        return host, port, await self.resolve(host, port)
