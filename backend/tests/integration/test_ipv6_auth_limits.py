"""Registration and password reset limits count an IPv6 /64, not single addresses (NFR-SEC-015).

A host can use every address of its /64, so a limit per address would not limit it at all.
"""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable

import httpx2 as httpx
import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.auth_support import CsrfClient, register, running_app
from tests.integration.reset_support import CONFIRM, NEW_PASSWORD, REQUEST, reset_settings

pytestmark = pytest.mark.anyio
Attempt = Callable[[CsrfClient], Awaitable[httpx.Response]]


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Accounts need PostgreSQL, counters need Redis."""


def email() -> str:
    return f"{secrets.token_hex(6)}@example.com"


async def do_register(client: CsrfClient) -> httpx.Response:
    return await register(client, email())


async def request_reset(client: CsrfClient) -> httpx.Response:
    return await client.post(REQUEST, json={"email": email()})


async def confirm_reset(client: CsrfClient) -> httpx.Response:
    return await client.post(CONFIRM, json={"token": "A" * 43, "new_password": NEW_PASSWORD})


LIMITED = pytest.mark.parametrize(
    ("attempt", "accepted"),
    [(do_register, 202), (request_reset, 202), (confirm_reset, 400)],
    ids=["registration", "reset request", "reset confirmation"],
)


async def statuses(settings: Settings, attempt: Attempt, addresses: list[str]) -> list[int]:
    codes = []
    for address in addresses:
        async with running_app(settings, client_ip=address) as (_, client):
            codes.append((await attempt(client)).status_code)
    return codes


@pytest.fixture
def two_allowed(database_settings: Settings) -> Settings:
    return reset_settings(
        database_settings,
        rate_limit_registration_per_hour=2,
        rate_limit_password_reset_ip_per_hour=2,
        rate_limit_signin_per_minute=2,  # also the rule of the reset confirmation
    )


@LIMITED
async def test_rotating_addresses_inside_one_network_does_not_help(
    two_allowed: Settings, attempt: Attempt, accepted: int
) -> None:
    net = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"
    other = f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"
    rotating = [f"{net}::1", f"{net}:aaaa:bbbb:cccc:dddd", f"{net}::2", f"{other}::1"]
    assert await statuses(two_allowed, attempt, rotating) == [accepted, accepted, 429, accepted]


@LIMITED
async def test_the_mapped_form_of_an_ipv4_address_is_the_same_client(
    two_allowed: Settings, attempt: Attempt, accepted: int
) -> None:
    prefix = f"10.{secrets.randbelow(256)}.{secrets.randbelow(256)}"
    same, neighbour = f"{prefix}.7", f"{prefix}.8"
    forms = [same, f"::ffff:{same}", same, neighbour]
    assert await statuses(two_allowed, attempt, forms) == [accepted, accepted, 429, accepted]
