"""Back-office customer list, detail, disable and enable (SHOP-044, FR-ADM-009)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import permissions
from app.core.permissions import Permission, Role
from app.core.settings import Settings
from app.modules.admin.customers import CustomerAdministration
from app.modules.admin.errors import LastAdministratorError
from app.modules.auth.authorization import Actor
from tests.integration.admin_support import count, grant_sql, signed_in, user_id_of
from tests.integration.auth_support import GOOD_PASSWORD, register, running_app, sign_in
from tests.integration.commerce_support import Seed, seed_products
from tests.integration.order_admin_support import (
    CUSTOMERS_URL,
    audit_entries,
    force_status,
    place_paid,
)
from tests.integration.security_audit_support import (
    clear_audit_budgets,
    flush_audit,
    security_rows,
)

pytestmark = pytest.mark.anyio
ADA = "ada@example.com"
BOB = "bob@example.com"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    """Sessions need Redis next to PostgreSQL; security entries need an unused budget."""
    await clear_audit_budgets(database_settings)


@pytest.fixture
async def seed(session: AsyncSession) -> Seed:
    return await seed_products(session)


async def test_list_is_masked_excludes_staff_and_never_leaks_raw_values(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    await place_paid(database_settings, seed.cheap, ADA, 1)
    await place_paid(database_settings, seed.cheap, BOB, 1)
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await admin.get(CUSTOMERS_URL)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        masked = [c["masked_email"] for c in body["items"]]
        assert masked == ["b***@example.com", "a***@example.com"]
        assert {c["masked_name"] for c in body["items"]} == {"A***"}
        assert body["pagination"]["total_items"] == 2  # the administrator is not listed
        for raw in (ADA, BOB, "root@example.com", "ada", "Ada"):
            assert raw not in response.text
        assert not {"email", "display_name"} & set(body["items"][0])
        found = await admin.get(CUSTOMERS_URL, params={"email": " ADA@example.com"})
        assert [c["masked_email"] for c in found.json()["items"]] == ["a***@example.com"]
        assert ADA not in found.text
        for nothing in ("nobody@example.com", "not-an-email", "root@example.com"):
            result = await admin.get(CUSTOMERS_URL, params={"email": nothing})
            assert result.json()["items"] == []
        page = (await admin.get(CUSTOMERS_URL, params={"page_size": 1, "page": 2})).json()
        assert [c["masked_email"] for c in page["items"]] == ["a***@example.com"]
        assert page["pagination"]["total_pages"] == 2


async def test_detail_has_full_email_stats_and_minimal_addresses(
    database_settings: Settings, clean_tables: Engine, seed: Seed
) -> None:
    await place_paid(database_settings, seed.cheap, ADA, 2)
    second = await place_paid(database_settings, seed.cheap, ADA, 1)
    force_status(clean_tables, second, "cancelled")
    with clean_tables.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO addresses (user_id, full_name, line1, city, postal_code, "
                "country_code, is_default) SELECT id, 'Ada L', '1 Secret Street', 'Springfield', "
                "'12345', 'US', true FROM users WHERE email = :e"
            ),
            {"e": ADA},
        )
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        ada_id = user_id_of(clean_tables, ADA)
        body = (await admin.get(f"{CUSTOMERS_URL}/{ada_id}")).json()
        assert (body["email"], body["display_name"], body["is_active"]) == (ADA, "Ada", True)
        assert (body["order_count"], body["is_staff"]) == (2, False)
        assert body["total_spent_cents"] == 2 * 1000 + 599  # the cancelled order is not spent
        addresses = [(a["city"], a["postal_code"]) for a in body["addresses"]]
        assert addresses == [("Springfield", "12345")]
        assert "Secret" not in str(body)
        assert "Ada L" not in str(body)
        missing = await admin.get(f"{CUSTOMERS_URL}/999999")
        assert (missing.status_code, missing.json()["code"]) == (404, "customer_not_found")


async def test_disable_revokes_sessions_blocks_sign_in_and_enable_restores_it(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        assert (await ada.get("/api/v1/orders")).status_code == 200
        url = f"{CUSTOMERS_URL}/{ada_id}"
        disabled = await admin.post(f"{url}/disable")
        assert disabled.status_code == 200
        assert disabled.json()["is_active"] is False
        assert (await ada.get("/api/v1/orders")).status_code == 401  # session revoked
        assert (await ada.get("/api/v1/auth/session")).json()["authenticated"] is False
        refused = await sign_in(ada, ADA, GOOD_PASSWORD)
        wrong = await sign_in(ada, ADA, "wrong password entirely")
        unknown = await sign_in(ada, "ghost@example.com", GOOD_PASSWORD)
        assert refused.status_code == wrong.status_code == unknown.status_code == 401
        assert refused.json()["code"] == "invalid_credentials"
        assert refused.json()["detail"] == wrong.json()["detail"] == unknown.json()["detail"]
        again = await admin.post(f"{url}/disable")  # idempotent: no second audit entry
        assert again.status_code == 200
        assert len(audit_entries(clean_tables, "customer.disable")) == 1
        enabled = await admin.post(f"{url}/enable")
        assert enabled.status_code == 200
        assert enabled.json()["is_active"] is True
        assert (await admin.post(f"{url}/enable")).status_code == 200  # idempotent
        assert (await sign_in(ada, ADA, GOOD_PASSWORD)).status_code == 200
        assert (await ada.get("/api/v1/orders")).status_code == 200
        rows = audit_entries(clean_tables, "customer.enable")
        assert len(rows) == 1
        assert rows[0]["target_id"] == str(ada_id)
        assert rows[0]["changes"] == {"is_active": {"before": False, "after": True}}


async def test_refusals_record_no_audit_entry(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (app, admin, admin_id):
        own = await admin.post(f"{CUSTOMERS_URL}/{admin_id}/disable")
        assert (own.status_code, own.json()["code"]) == (409, "cannot_disable_self")
        unknown = await admin.post(f"{CUSTOMERS_URL}/999999/disable")
        assert (unknown.status_code, unknown.json()["code"]) == (404, "customer_not_found")
        assert (await admin.post(f"{CUSTOMERS_URL}/0/disable")).status_code == 422
        await flush_audit(app)
        # no write entry; the refused attempt on the own account is a security entry
        assert [row["action"] for row in security_rows(clean_tables)] == ["customer.access_refused"]
        assert count(clean_tables, "SELECT count(*) FROM users WHERE is_active") == 1


async def test_back_office_accounts_need_roles_manage_and_are_not_listed(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, "two@example.com") as (_, two, two_id),
    ):
        reduced = frozenset(Permission) - {Permission.ROLES_MANAGE}
        monkeypatch.setitem(permissions.ROLE_PERMISSIONS, Role.ADMINISTRATOR, reduced)
        denied = await admin.post(f"{CUSTOMERS_URL}/{two_id}/disable")
        assert (denied.status_code, denied.json()["code"]) == (404, "customer_not_found")
        assert audit_entries(clean_tables, "customer.disable") == []
        monkeypatch.undo()
        allowed = await admin.post(f"{CUSTOMERS_URL}/{two_id}/disable")
        assert allowed.status_code == 200
        assert allowed.json()["is_staff"] is True
        assert (await two.get(CUSTOMERS_URL)).status_code == 401  # sessions revoked


async def test_the_last_active_administrator_cannot_be_disabled(
    database_settings: Settings, clean_tables: Engine, session: AsyncSession
) -> None:
    """Reachable only by an actor who is not an active administrator (a future role holding
    `customers.write` and `roles.manage`), so the use case is driven directly."""
    async with running_app(database_settings) as (_, client):
        await register(client, "root@example.com")
    root_id = grant_sql(clean_tables, "root@example.com")
    actor = Actor(999_999, frozenset(), frozenset(Permission), "x")
    service = CustomerAdministration(session, sessions=None)  # type: ignore[arg-type]
    with pytest.raises(LastAdministratorError):
        await service.disable(actor, root_id)
    assert count(clean_tables, "SELECT count(*) FROM users WHERE is_active") == 1
    assert count(clean_tables, "SELECT count(*) FROM audit_events") == 0


async def test_customer_routes_authorization(
    database_settings: Settings, clean_tables: Engine
) -> None:
    routes = [
        ("GET", CUSTOMERS_URL),
        ("GET", f"{CUSTOMERS_URL}/1"),
        ("POST", f"{CUSTOMERS_URL}/1/disable"),
        ("POST", f"{CUSTOMERS_URL}/1/enable"),
    ]
    async with running_app(database_settings) as (_, guest):
        await guest.get("/api/v1/auth/csrf")
        for method, url in routes:
            assert (await guest.request(method, url)).status_code == 401
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, _):
        for method, url in routes:
            assert (await ada.request(method, url)).status_code == 403, (method, url)
