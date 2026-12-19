"""One identifier per client network for address-based limits (SECURITY section 9).

An IPv4 address counts as itself; an IPv6 address counts as its /64 network, because one
household or host can rotate through 2^64 addresses of it.
"""

from __future__ import annotations

import ipaddress


def client_network(client_ip: str) -> str:
    """The network that limits count for `client_ip`; an unparsable value is used as is."""
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return client_ip
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped  # ::ffff:a.b.c.d is the IPv4 client, not one shared /64
    if isinstance(address, ipaddress.IPv6Address):
        address = ipaddress.ip_network(f"{address}/64", strict=False).network_address
    return str(address)
