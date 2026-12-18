"""Who is asking, as opaque keyed hashes (no personal data reaches limits, budgets or prompts).

Every key is an HMAC-SHA256 under `AI_KEY_SALT` (`KeyHasher`, SHOP-082), never a bare hash.

* `session_id`: the session hash; conversations are bound to it.
* `budget_key`: keys the Gatekeeper's per-session token budget by the real session: the keyed
  user ID when signed in (so signing in elsewhere shares one budget), else the keyed session
  ID. Guests behind one address therefore never share a budget.
* `ip_key`: keys the per-address token budget (`AI_TOKENS_PER_IP_PER_HOUR`), so rotating guest
  sessions never buys more tokens than that cap.
* `rate_session` and `rate_ip`: the identifiers of the message rate limits (a keyed digest of
  the session and of the trusted-proxy-aware address; the limiter hashes them once more). Rotating
  guest sessions to reset a session budget is bounded by the per-IP limit (120 requests per hour
  by default) times the bounded cost of a turn, and by the global daily token budget.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from app.modules.ai.keys import KeyHasher


def address_key(client_ip: str, hasher: KeyHasher) -> str:
    """One key per client address; an IPv6 address counts as its /64 network (a household or
    host can rotate through 2^64 addresses). An unparsable value is used as is."""
    return hasher.digest("ip", _network(client_ip))


def _network(client_ip: str) -> str:
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return client_ip
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped  # ::ffff:a.b.c.d is the IPv4 client, not one shared /64
    if isinstance(address, ipaddress.IPv6Address):
        address = ipaddress.ip_network(f"{address}/64", strict=False).network_address
    return str(address)


@dataclass(frozen=True, slots=True)
class Requester:
    session_id: str
    client_ip: str
    budget_key: str
    ip_key: str
    rate_session: str
    rate_ip: str

    @classmethod
    def of(
        cls, session_id: str, client_ip: str, user_id: int | None, hasher: KeyHasher
    ) -> Requester:
        key = (
            hasher.digest("user", str(user_id))
            if user_id is not None
            else hasher.digest("session", session_id)
        )
        ip_key = address_key(client_ip, hasher)
        return cls(
            session_id, client_ip, key, ip_key,
            rate_session=hasher.digest("rate-session", session_id),
            rate_ip=hasher.digest("rate-ip", _network(client_ip)),
        )  # fmt: skip
