"""Address-based limits outside search count an IPv6 /64, not single addresses (NFR-SEC-015).

A host can use every address of its /64, so a limit per address would not limit it at all.
"""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable

import httpx2 as httpx
import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.platform.rate_limit import RateDecision, RateLimiter, RateRule
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    CsrfClient,
    register,
    running_app,
    sign_in,
)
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


async def failed_sign_in(client: CsrfClient) -> httpx.Response:
    return await sign_in(client, email(), "not the right passphrase")  # another account each time


async def mfa_code(client: CsrfClient) -> httpx.Response:
    return await client.post(f"{API}/mfa/verify", json={"code": "000000"})


async def image(client: CsrfClient) -> httpx.Response:
    return await client.get(f"/api/v1/media/{'a' * 64}.png")


LIMITED = pytest.mark.parametrize(
    ("attempt", "accepted"),
    [
        (do_register, 202),
        (request_reset, 202),
        (confirm_reset, 400),
        (failed_sign_in, 401),
        (mfa_code, 401),
        (image, 404),
    ],
    ids=["registration", "reset request", "reset confirmation", "sign-in", "MFA", "image"],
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
        rate_limit_signin_per_minute=2,  # also the rule of MFA and the reset confirmation
        rate_limit_media_per_minute=2,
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


def network() -> str:
    return f"2001:db8:{secrets.randbelow(65536):x}:{secrets.randbelow(65536):x}"


async def account(settings: Settings, address: str) -> str:
    async with running_app(settings, client_ip=address) as (_, client):
        name = email()
        assert (await register(client, name)).status_code == 202
        return name


async def signs_in(settings: Settings, address: str, name: str, password: str) -> int:
    async with running_app(settings, client_ip=address) as (_, client):
        return (await sign_in(client, name, password)).status_code


async def test_people_sharing_a_network_can_all_sign_in(two_allowed: Settings) -> None:
    """Successful sign-ins are refunded for the network, whichever of its addresses is used."""
    home = network()
    names = [await account(two_allowed, f"{network()}::1") for _ in range(4)]
    codes = [
        await signs_in(two_allowed, f"{home}::{number}", name, GOOD_PASSWORD)
        for number, name in enumerate(names + names, start=1)
    ]
    assert codes == [200] * 8


async def test_guessing_from_one_network_does_not_lock_the_owner_elsewhere(
    two_allowed: Settings,
) -> None:
    settings = two_allowed.model_copy(update={"rate_limit_signin_account_per_hour": 100})
    owner, attacker, home = email(), network(), network()
    async with running_app(settings, client_ip=f"{home}::1") as (_, client):
        assert (await register(client, owner)).status_code == 202
    assert await signs_in(settings, f"{attacker}::1", owner, "a wrong passphrase") == 401
    for number in range(2, 6):  # other accounts, other addresses: the network itself is locked
        await signs_in(settings, f"{attacker}::{number}", email(), "a wrong passphrase")
    assert await signs_in(settings, f"{attacker}::99", email(), "a wrong passphrase") == 429
    assert await signs_in(settings, f"{home}::7", owner, GOOD_PASSWORD) == 200


async def test_guesses_spread_over_networks_still_meet_the_account_limit(
    two_allowed: Settings,
) -> None:
    owner = await account(two_allowed, f"{network()}::1")
    guesses = [
        await signs_in(two_allowed, f"{network()}::1", owner, "a wrong passphrase")
        for _ in range(3)
    ]
    assert guesses == [401, 401, 429]


async def test_a_forged_address_does_not_choose_the_network(two_allowed: Settings) -> None:
    """Only a trusted proxy may name the client; a direct peer is counted as itself."""
    codes = []
    async with running_app(two_allowed, client_ip=f"{network()}::1") as (_, client):
        for _ in range(3):
            forged = {"X-Forwarded-For": f"{network()}::1", "X-Real-IP": f"{network()}::1"}
            codes.append((await sign_in(client, email(), "a wrong one", forged)).status_code)
    assert codes == [401, 401, 429]


@pytest.mark.parametrize(
    ("address", "counted"),
    [("2001:db8:1:2:aaaa::9", "2001:db8:1:2::"), ("10.1.2.3", "10.1.2.3")],
    ids=["IPv6 as its network", "IPv4 unchanged"],
)
async def test_sign_in_counts_the_network_alone_and_together_with_the_account(
    two_allowed: Settings, monkeypatch: pytest.MonkeyPatch, address: str, counted: str
) -> None:
    charged: dict[str, str] = {}

    async def record(_self: RateLimiter, rule: RateRule, identifier: str) -> RateDecision:
        charged[rule.scope] = identifier
        return RateDecision(True)

    async def record_together(
        self: RateLimiter, checks: list[tuple[RateRule, str]]
    ) -> list[RateDecision]:
        return [await record(self, rule, identifier) for rule, identifier in checks]

    monkeypatch.setattr(RateLimiter, "hit", record)
    monkeypatch.setattr(RateLimiter, "hit_all", record_together)
    name = email()
    assert await signs_in(two_allowed, address, name, "a wrong passphrase") == 401
    assert charged["signin-ip"] == counted
    assert charged["signin-pair"] == f"{counted}|{name}"
    assert charged["signin-account"] == name
