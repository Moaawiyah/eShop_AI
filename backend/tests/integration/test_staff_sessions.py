"""Staff sessions (SHOP-040): stricter timeouts, no shopping, and mass-assignment safety."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, count, signed_in, user_id_of
from tests.integration.auth_support import (
    GOOD_PASSWORD,
    FakeClock,
    register,
    running_app,
    sign_in,
)

pytestmark = pytest.mark.anyio
API = "/api/v1"
NEW_PASSWORD = "a different long passphrase 42"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def test_staff_sessions_are_not_shoppers(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        for method, url in (
            ("GET", f"{API}/cart"),
            ("PUT", f"{API}/cart/items/1"),
            ("GET", f"{API}/orders"),
            ("POST", f"{API}/orders"),
            ("GET", f"{API}/me"),
            ("GET", f"{API}/me/wishlist"),
            ("GET", f"{API}/me/addresses"),
        ):
            response = await admin.request(method, url, json={} if method != "GET" else None)
            assert response.status_code == 403, (method, url)
            assert response.json()["code"] == "back_office_account"
        assert (await admin.get(f"{API}/auth/session")).json()["authenticated"] is True


async def test_staff_can_change_their_password_and_stay_staff(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        body = {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD}
        assert (await admin.post(f"{API}/auth/password", json=body)).status_code == 204
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200  # still a staff session


async def test_staff_sessions_use_the_stricter_idle_timeout(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with signed_in(database_settings, clean_tables, clock=clock) as (_, admin, _):
        clock.advance(minutes=14)
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200  # refreshes the session
        clock.advance(minutes=14)
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200
        clock.advance(minutes=16)  # idle past 15 minutes
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 401
    # A customer keeps the 30 minute idle limit: 20 minutes idle is fine, 31 is not.
    async with signed_in(
        database_settings, clean_tables, "bob@example.com", role=None, clock=clock
    ) as (
        _,
        bob,
        _,
    ):
        clock.advance(minutes=20)
        assert (await bob.get(f"{API}/auth/session")).json()["authenticated"] is True
        clock.advance(minutes=31)
        assert (await bob.get(f"{API}/auth/session")).json()["authenticated"] is False


async def test_staff_sessions_use_the_stricter_absolute_timeout(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with signed_in(database_settings, clean_tables, clock=clock) as (_, admin, _):
        for _step in range(47):  # active every 10 minutes for 7 h 50 min
            clock.advance(minutes=10)
            assert (await admin.get(f"{ADMIN}/audit")).status_code == 200
        clock.advance(minutes=11)  # past the 8 hour limit, though never idle
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 401


async def test_the_admin_limits_come_from_settings(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    custom = database_settings.model_copy(update={"admin_session_idle_timeout_minutes": 2})
    async with signed_in(custom, clean_tables, clock=clock) as (_, admin, _):
        clock.advance(minutes=3)
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 401


MASS_ASSIGNMENT = {
    "roles": ["administrator"],
    "role": "administrator",
    "permissions": ["roles.manage"],
    "is_active": False,
    "is_admin": True,
}


async def test_no_customer_write_endpoint_accepts_roles_or_account_flags(
    database_settings: Settings, clean_tables: Engine
) -> None:
    address = {
        "full_name": "Ada Lovelace",
        "line1": "1 Example Street",
        "city": "Springfield",
        "postal_code": "12345",
        "country_code": "US",
    }
    bodies: list[tuple[str, str, dict[str, Any]]] = [
        ("PATCH", f"{API}/me", {"display_name": "X"}),
        ("POST", f"{API}/me/addresses", address),
        (
            "POST",
            f"{API}/auth/password",
            {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
        ),
        ("POST", f"{API}/orders", {}),
    ]
    async with running_app(database_settings) as (_, anon):
        body = {"email": "eve@example.com", "display_name": "Eve", "password": GOOD_PASSWORD}
        for field, value in MASS_ASSIGNMENT.items():
            assert (
                await anon.post(f"{API}/auth/register", json={**body, field: value})
            ).status_code == 422
        assert (
            await anon.post(f"{API}/auth/sign-in", json={**body, "roles": ["administrator"]})
        ).status_code in (
            401,
            422,
        )
    async with signed_in(database_settings, clean_tables, "ada@example.com", role=None) as (
        _,
        ada,
        ada_id,
    ):
        for method, url, base in bodies:
            for field, value in MASS_ASSIGNMENT.items():
                response = await ada.request(method, url, json={**base, field: value})
                assert response.status_code == 422, (method, url, field)
        profile = (await ada.get(f"{API}/me")).json()
        assert profile == {"email": "ada@example.com", "display_name": "Ada"}
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 0
    assert (
        count(clean_tables, "SELECT count(*) FROM users WHERE id = :u AND is_active", u=ada_id) == 1
    )


async def test_registering_does_not_create_a_staff_account(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        assert (await register(client, "new@example.com")).status_code == 202
        assert (await sign_in(client, "new@example.com")).status_code == 200
        body = (await client.get(f"{API}/auth/session")).json()
        assert body["roles"] == []
        assert body["permissions"] == []
        assert (await client.get(f"{ADMIN}/users")).status_code == 403
    assert user_id_of(clean_tables, "new@example.com") > 0
    assert count(clean_tables, "SELECT count(*) FROM user_roles") == 0
