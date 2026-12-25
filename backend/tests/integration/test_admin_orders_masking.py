"""Staff order lists show masked data (m4-02, FR-ADM-009); detail and search are unchanged."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role
from app.core.settings import Settings
from tests.integration.admin_support import grant_sql, signed_in, user_id_of
from tests.integration.auth_support import running_app, sign_in
from tests.integration.commerce_support import Seed, seed_products
from tests.integration.order_admin_support import ORDERS_URL, place_paid

pytestmark = pytest.mark.anyio
MANAGER = "manager@example.com"
BOSS = "boss@example.com"
OWN_ORDERS = "/api/v1/orders"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


def rename(engine: Engine, email: str, name: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE users SET display_name = :n WHERE lower(email) = :e"),
            {"n": name, "e": email},
        )


@pytest.mark.parametrize(
    ("email", "name", "masked_email", "masked_name"),
    [
        ("ada@example.com", "Ada Lovelace", "a***@example.com", "A*** L***"),
        ("q@x.io", "Q", "q***@x.io", "Q***"),
        ("o'neil+shop.tag@mail.example.co.uk", "zed", "o***@mail.example.co.uk", "z***"),
        ("nina@example.com", "nina@example.com", "n***@example.com", "n***"),
    ],
)
async def test_the_list_never_carries_the_address_or_the_name(
    database_settings: Settings,
    clean_tables: Engine,
    seed: Seed,
    email: str,
    name: str,
    masked_email: str,
    masked_name: str,
) -> None:
    number = await place_paid(database_settings, seed.cheap, email, 1)
    rename(clean_tables, email, name)
    async with signed_in(database_settings, clean_tables, MANAGER, role="order_manager") as (
        _,
        manager,
        _,
    ):
        queries: list[dict[str, str]] = [
            {},
            {"q": email},
            {"q": email.upper()},
            {"q": number},
            {"status": "paid"},
            {"q": email, "page_size": "500"},  # refused: the error must not echo the query
            {"q": email + "x" * 260},
        ]
        for query in queries:
            response = await manager.get(ORDERS_URL, params=query)
            assert email.lower() not in response.text.lower(), query
        items = (await manager.get(ORDERS_URL, params={"q": email})).json()["items"]
        assert [o["order_number"] for o in items] == [number]
        assert items[0]["customer"] == {
            "id": user_id_of(clean_tables, email),
            "masked_email": masked_email,
            "masked_name": masked_name,
        }
        for partial in (email[:3], email.split("@")[0], "@" + email.split("@")[1], email[1:]):
            found = (await manager.get(ORDERS_URL, params={"q": partial})).json()
            assert found["items"] == [], partial


@pytest.mark.parametrize("role", list(Role))
async def test_only_order_readers_get_the_list(
    database_settings: Settings, clean_tables: Engine, seed: Seed, role: Role
) -> None:
    await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    async with signed_in(database_settings, clean_tables, MANAGER, role=role.value) as (_, c, _):
        response = await c.get(ORDERS_URL)
    allowed = Permission.ORDERS_READ in ROLE_PERMISSIONS[role]
    assert response.status_code == (200 if allowed else 403)
    assert "ada@example.com" not in response.text


async def test_customers_and_anonymous_get_nothing(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    async with running_app(database_settings) as (_, client):
        anonymous = await client.get(ORDERS_URL)
    async with signed_in(database_settings, clean_tables, "eve@example.com", role=None) as (
        _,
        customer,
        _,
    ):
        refused = await customer.get(ORDERS_URL)
    assert (anonymous.status_code, refused.status_code) == (401, 403)
    assert "ada@" not in anonymous.text + refused.text


@pytest.mark.parametrize("staff_role", [None, "administrator"])
async def test_every_account_is_masked_in_the_list_and_whole_in_detail_and_search(
    database_settings: Settings, clean_tables: Engine, seed: Seed, staff_role: str | None
) -> None:
    number = await place_paid(database_settings, seed.cheap, BOSS, 1)
    rename(clean_tables, BOSS, "Grace Hopper")
    if staff_role:
        grant_sql(clean_tables, BOSS, staff_role)
    async with signed_in(database_settings, clean_tables, MANAGER, role="order_manager") as (
        _,
        manager,
        _,
    ):
        listed = (await manager.get(ORDERS_URL)).json()["items"]
        found = (await manager.get(ORDERS_URL, params={"q": BOSS})).json()["items"]
        detail = await manager.get(f"{ORDERS_URL}/{number}")
        moved = await manager.post(
            f"{ORDERS_URL}/{number}/transitions", json={"status": "processing"}
        )
    assert listed == found
    assert [o["order_number"] for o in found] == [number]
    assert listed[0]["customer"] == {
        "id": user_id_of(clean_tables, BOSS),
        "masked_email": "b***@example.com",
        "masked_name": "G*** H***",
    }
    for response in (detail, moved):
        assert response.status_code == 200
        customer = response.json()["customer"]
        assert (customer["email"], customer["display_name"]) == (BOSS, "Grace Hopper")
        address = response.json()["shipping_address"]
        assert (address["full_name"], address["line1"]) == ("Ada Lovelace", "1 Example Street")


async def test_the_customers_own_pages_keep_the_full_address(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    number = await place_paid(database_settings, seed.cheap, "ada@example.com", 1)
    async with running_app(database_settings) as (_, ada):
        assert (await sign_in(ada, "ada@example.com")).status_code == 200
        own = (await ada.get(f"{OWN_ORDERS}/{number}")).json()
        me = await ada.get("/api/v1/auth/session")
    assert own["shipping_address"]["full_name"] == "Ada Lovelace"
    assert own["shipping_address"]["line1"] == "1 Example Street"
    assert "ada@example.com" in me.text
