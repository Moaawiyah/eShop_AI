"""Profile and saved addresses (SHOP-038; FR-PROF-001, FR-PROF-002)."""

from __future__ import annotations

from typing import Any

import httpx2 as httpx
import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.auth_support import running_app
from tests.integration.commerce_support import customer_client, scalar

pytestmark = pytest.mark.anyio
ME = "/api/v1/me"
ADDRESSES = f"{ME}/addresses"


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


def address(**overrides: Any) -> dict[str, Any]:
    base = {
        "full_name": "Ada Lovelace",
        "line1": "1 Example Street",
        "city": "Springfield",
        "postal_code": "12345",
        "country_code": "US",
    }
    return {**base, **overrides}


async def add(client: httpx.AsyncClient, **overrides: Any) -> dict[str, Any]:
    response = await client.post(ADDRESSES, json=address(**overrides))
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    return created


async def test_profile_read_and_rename(database_settings: Settings) -> None:
    async with customer_client(database_settings) as (_, client):
        profile = await client.get(ME)
        assert profile.json() == {"email": "ada@example.com", "display_name": "Ada"}
        assert profile.headers["cache-control"] == "no-store"
        changed = await client.patch(ME, json={"display_name": "  Countess Ada  "})
        assert changed.json() == {"email": "ada@example.com", "display_name": "Countess Ada"}
        assert (await client.get(ME)).json()["display_name"] == "Countess Ada"
        assert (await client.get("/api/v1/auth/session")).json()["user"]["display_name"] == (
            "Countess Ada"
        )


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"display_name": ""},
        {"display_name": "   "},
        {"display_name": "x" * 81},
        {"display_name": 5},
        {"display_name": "Ada", "email": "evil@example.com"},
        {"display_name": "Ada", "password_hash": "x"},
    ],
)
async def test_invalid_profile_changes_are_rejected(
    database_settings: Settings, body: dict[str, Any]
) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.patch(ME, json=body)).status_code == 422
        assert (await client.get(ME)).json()["email"] == "ada@example.com"


async def test_addresses_default_rules(database_settings: Settings) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.get(ADDRESSES)).json() == {"items": []}
        first = await add(client)
        second = await add(client, line1="2 Second Street")
        assert (first["is_default"], second["is_default"]) == (True, False)  # the first is default
        third = await add(client, line1="3 Third Street", is_default=True)
        assert third["is_default"] is True
        listed = (await client.get(ADDRESSES)).json()["items"]
        assert [a["id"] for a in listed] == [third["id"], first["id"], second["id"]]
        assert [a["is_default"] for a in listed] == [True, False, False]
        moved = await client.patch(f"{ADDRESSES}/{second['id']}", json={"is_default": True})
        assert moved.json()["is_default"] is True
        defaults = [
            a["id"] for a in (await client.get(ADDRESSES)).json()["items"] if a["is_default"]
        ]
        assert defaults == [second["id"]]  # never two defaults


async def test_partial_update_and_clearing_optional_fields(database_settings: Settings) -> None:
    async with customer_client(database_settings) as (_, client):
        created = await add(client, line2="Apt 4", region="IL")
        url = f"{ADDRESSES}/{created['id']}"
        changed = (
            await client.patch(
                url, json={"city": "Shelbyville", "country_code": "ca", "line2": None}
            )
        ).json()
        assert (changed["city"], changed["country_code"], changed["line2"]) == (
            "Shelbyville",
            "CA",
            None,
        )
        assert (changed["line1"], changed["region"]) == ("1 Example Street", "IL")


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"city": None},
        {"country_code": "ZZ"},
        {"postal_code": "<script>"},
        {"line1": ""},
        {"id": 5},
        {"is_default": "yes"},
        {"user_id": 1},
    ],
)
async def test_invalid_address_changes_are_rejected(
    database_settings: Settings, body: dict[str, Any]
) -> None:
    async with customer_client(database_settings) as (_, client):
        created = await add(client)
        assert (await client.patch(f"{ADDRESSES}/{created['id']}", json=body)).status_code == 422
        assert (await client.get(ADDRESSES)).json()["items"][0]["line1"] == "1 Example Street"


@pytest.mark.parametrize(
    "overrides",
    [
        {"country_code": "XX"},
        {"full_name": ""},
        {"postal_code": "a" * 13},
        {"line1": "x" * 121},
        {"extra": "field"},
        {"is_default": "true"},
    ],
)
async def test_invalid_new_addresses_are_rejected(
    database_settings: Settings, overrides: dict[str, Any]
) -> None:
    async with customer_client(database_settings) as (_, client):
        assert (await client.post(ADDRESSES, json=address(**overrides))).status_code == 422


async def test_deleting_the_default_promotes_the_newest_remaining(
    database_settings: Settings,
) -> None:
    async with customer_client(database_settings) as (_, client):
        first = await add(client)
        second = await add(client, line1="2 Second Street")
        third = await add(client, line1="3 Third Street")
        assert (await client.delete(f"{ADDRESSES}/{first['id']}")).status_code == 204
        listed = (await client.get(ADDRESSES)).json()["items"]
        assert [(a["id"], a["is_default"]) for a in listed] == [
            (third["id"], True),
            (second["id"], False),
        ]
        assert (await client.delete(f"{ADDRESSES}/{first['id']}")).status_code == 404


async def test_at_most_ten_addresses(database_settings: Settings, clean_tables: Engine) -> None:
    async with customer_client(database_settings) as (_, client):
        for number in range(10):
            await add(client, line1=f"{number + 1} Long Street")
        refused = await client.post(ADDRESSES, json=address())
        assert refused.status_code == 409
        assert refused.json()["code"] == "address_limit_reached"
        await client.delete(f"{ADDRESSES}/{(await client.get(ADDRESSES)).json()['items'][0]['id']}")
        await add(client)  # room again
    assert scalar(clean_tables, "SELECT count(*) FROM addresses") == 10


async def test_the_limit_holds_under_concurrent_creation(
    database_settings: Settings, clean_tables: Engine
) -> None:
    import asyncio

    async with customer_client(database_settings) as (_, client):
        responses = await asyncio.gather(
            *(client.post(ADDRESSES, json=address(line1=f"{n} Rush Road")) for n in range(14))
        )
        assert sorted(r.status_code for r in responses).count(201) == 10
        assert {r.status_code for r in responses} == {201, 409}
    assert scalar(clean_tables, "SELECT count(*) FROM addresses") == 10
    assert scalar(clean_tables, "SELECT count(*) FROM addresses WHERE is_default") == 1


async def test_guests_and_missing_csrf(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, guest):
        for method, url in (("GET", ME), ("PATCH", ME), ("GET", ADDRESSES), ("POST", ADDRESSES)):
            response = await guest.request(method, url, json={})
            assert response.status_code == 401, (method, url)
    async with customer_client(database_settings) as (_, client):
        created = await add(client)
        client.auto_csrf = False
        for method, url in (
            ("PATCH", ME),
            ("POST", ADDRESSES),
            ("PATCH", f"{ADDRESSES}/{created['id']}"),
            ("DELETE", f"{ADDRESSES}/{created['id']}"),
        ):
            response = await client.request(method, url, json={"display_name": "x"})
            assert response.status_code == 403, (method, url)
        assert (await client.get(ADDRESSES)).status_code == 200
