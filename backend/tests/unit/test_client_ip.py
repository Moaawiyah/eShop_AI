"""Client address resolution behind the frontend proxy (SHOP-033, SECURITY section 9)."""

from __future__ import annotations

import httpx2 as httpx
import pytest
from fastapi import FastAPI, Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.platform.rate_limit_http import client_ip

pytestmark = pytest.mark.anyio
FRONTEND = "172.29.0.10"


async def resolve(peer: str, forwarded: str | None) -> str:
    """The address `client_ip` sees for a request arriving from `peer`, with only the
    frontend trusted (what `app.__main__` configures through FORWARDED_ALLOW_IPS)."""
    app = FastAPI()

    @app.get("/ip")
    async def ip(request: Request) -> str:
        return client_ip(request)

    wrapped = ProxyHeadersMiddleware(app, trusted_hosts=FRONTEND)
    transport = httpx.ASGITransport(app=wrapped, client=(peer, 5000))
    headers = {"X-Forwarded-For": forwarded} if forwarded else {}
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return str((await client.get("/ip", headers=headers)).json())


async def test_the_rightmost_untrusted_entry_wins_so_a_spoofed_prefix_is_ignored() -> None:
    # The client sent "spoofed"; the edge proxy appended the real address it saw.
    assert await resolve(FRONTEND, "203.0.113.50, 198.51.100.7") == "198.51.100.7"


async def test_trusted_proxies_in_the_chain_are_skipped() -> None:
    assert await resolve(FRONTEND, f"198.51.100.7, {FRONTEND}") == "198.51.100.7"


async def test_a_single_forwarded_address_is_used_from_the_trusted_proxy() -> None:
    assert await resolve(FRONTEND, "198.51.100.7") == "198.51.100.7"
    assert await resolve(FRONTEND, "2001:db8::7") == "2001:db8::7"


async def test_the_header_is_ignored_from_untrusted_peers() -> None:
    assert await resolve("198.51.100.99", "203.0.113.50") == "198.51.100.99"


async def test_without_the_header_the_peer_address_is_used() -> None:
    assert await resolve(FRONTEND, None) == FRONTEND


async def test_a_spoofed_chain_naming_the_proxy_from_an_untrusted_peer_is_ignored() -> None:
    # A direct client cannot launder its address by listing the frontend in the chain.
    assert await resolve("198.51.100.99", f"203.0.113.50, {FRONTEND}") == "198.51.100.99"


async def test_rotating_spoofed_addresses_from_an_untrusted_peer_share_one_address() -> None:
    addresses = {await resolve("198.51.100.99", f"203.0.113.{n}") for n in range(1, 6)}
    assert addresses == {"198.51.100.99"}
