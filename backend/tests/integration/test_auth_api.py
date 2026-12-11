"""Auth API against real PostgreSQL and Redis (SHOP-031; AC-001, AC-004, FR-AUTH-001 to 008)."""

from __future__ import annotations

import httpx2 as httpx
import pytest
from argon2 import PasswordHasher
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.main import create_app
from app.modules.auth.passwords import PasswordService
from app.modules.auth.service import AuthService
from app.modules.users import UsersService
from tests.conftest import LogCapture
from tests.integration.auth_support import (
    API,
    CHEAP_HASHER,
    GOOD_PASSWORD,
    CsrfClient,
    FakeClock,
    register,
    replace_cookie,
    running_app,
    sign_in,
)

pytestmark = pytest.mark.anyio
EMAIL = "ada@example.com"
VOLATILE = {"x-request-id", "date"}


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


def stable(response: httpx.Response) -> tuple[int, dict[str, str], str]:
    """Status, headers and body without per-request values (correlation IDs)."""
    headers = {k: v for k, v in response.headers.items() if k not in VOLATILE}
    body = response.text.replace(response.headers.get("x-request-id", "-"), "<id>")
    return response.status_code, headers, body


async def test_register_sign_in_session_sign_out(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        registered = await register(client)
        assert registered.status_code == 202
        assert (await client.get(f"{API}/session")).json() == {
            "authenticated": False,
            "user": None,
            "roles": [],
            "permissions": [],
        }

        signed_in = await sign_in(client, "ADA@Example.com")
        assert signed_in.status_code == 200
        assert signed_in.json() == {
            "user": {"email": EMAIL, "display_name": "Ada"},
            "mfa_required": False,
        }
        assert "no-store" in signed_in.headers["cache-control"]

        session = (await client.get(f"{API}/session")).json()
        assert session == {
            "authenticated": True,
            "user": {"email": EMAIL, "display_name": "Ada"},
            "roles": [],  # a customer holds no back-office role or permission
            "permissions": [],
        }
        assert "password" not in (await client.get(f"{API}/session")).text

        signed_out = await client.post(f"{API}/sign-out")
        assert signed_out.status_code == 204
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False


async def test_csrf_endpoint_creates_one_guest_session(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        first = await client.get(f"{API}/csrf")
        second = await client.get(f"{API}/csrf")
        assert first.status_code == 200
        assert first.headers["cache-control"] == "no-store"
        assert len(first.json()["csrf_token"]) >= 43
        assert second.json() == first.json()
        assert "set-cookie" not in second.headers
        async with running_app(database_settings) as (_, other):
            assert (await other.get(f"{API}/csrf")).json() != first.json()


async def test_cookie_attributes_in_local_http_mode(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        cookie = (await client.get(f"{API}/csrf")).headers["set-cookie"]
    attributes = [part.strip().lower() for part in cookie.split(";")]
    assert cookie.startswith("eshop_session=")
    assert {"httponly", "path=/", "samesite=lax"} <= set(attributes)
    assert "secure" not in attributes
    assert not any(a.startswith("domain") for a in attributes)


async def test_cookie_attributes_in_secure_mode(database_settings: Settings) -> None:
    settings = database_settings.model_copy(
        update={"session_cookie_secure": True, "session_cookie_samesite": "strict"}
    )
    async with running_app(settings, base_url="https://test") as (_, client):
        cookie = (await client.get(f"{API}/csrf")).headers["set-cookie"]
        attributes = [part.strip().lower() for part in cookie.split(";")]
        assert cookie.startswith("__Host-eshop_session=")
        assert {"httponly", "secure", "path=/", "samesite=strict"} <= set(attributes)
        assert not any(a.startswith("domain") for a in attributes)
        assert (await client.get(f"{API}/csrf")).status_code == 200  # cookie round trip


async def test_registration_responses_are_identical_for_new_and_existing_emails(
    database_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    hashed: list[str] = []
    original = PasswordService.hash

    async def spy(self: PasswordService, password: str) -> str:
        hashed.append(password)
        return await original(self, password)

    monkeypatch.setattr(PasswordService, "hash", spy)
    async with running_app(database_settings) as (_, client):
        new = await register(client, EMAIL)
        existing = await register(client, "ADA@example.com", "another long password")
        assert stable(new) == stable(existing)
        assert new.status_code == 202
        assert len(hashed) == 2  # same work in both branches
        # The original password still works: the duplicate did not overwrite the account.
        assert (await sign_in(client)).status_code == 200


async def test_policy_errors_do_not_depend_on_account_existence(
    database_settings: Settings,
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        for email in (EMAIL, "unknown@example.com"):
            short = await register(client, email, "short")
            common = await register(client, email, "1q2w3e4r5t6y")
            same = await register(client, "same.address@example.com", "same.address@example.com")
            assert (short.status_code, short.json()["code"]) == (422, "password_policy")
            assert common.json()["code"] == "password_policy"
            assert same.json()["code"] == "password_policy"
            assert "correlation_id" in short.json()


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "display_name": "Ada", "password": GOOD_PASSWORD},
        {"email": EMAIL, "display_name": "", "password": GOOD_PASSWORD},
        {"email": EMAIL, "display_name": "bad\x00name", "password": GOOD_PASSWORD},
        {"email": EMAIL, "display_name": "Ada", "password": GOOD_PASSWORD, "role": "admin"},
        {"email": EMAIL, "display_name": "Ada"},
    ],
)
async def test_invalid_registration_bodies_are_rejected(
    database_settings: Settings, body: dict[str, str]
) -> None:
    async with running_app(database_settings) as (_, client):
        response = await client.post(f"{API}/register", json=body)
        assert response.status_code == 422
        assert GOOD_PASSWORD not in response.text


async def test_failed_sign_ins_are_indistinguishable(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        await register(client, "gone@example.com")
        with clean_tables.begin() as conn:
            conn.execute(
                text("UPDATE users SET is_active = false WHERE email = 'gone@example.com'")
            )
        wrong = await sign_in(client, password="not the password")
        unknown = await sign_in(client, "nobody@example.com")
        inactive = await sign_in(client, "gone@example.com")
        inactive_ok_password = await sign_in(client, "gone@example.com", GOOD_PASSWORD)
        assert {r.status_code for r in (wrong, unknown, inactive, inactive_ok_password)} == {401}
        assert stable(wrong) == stable(unknown) == stable(inactive) == stable(inactive_ok_password)
        assert wrong.json()["code"] == "invalid_credentials"
        assert "set-cookie" not in wrong.headers
    events = [r for r in log_capture.records if r.get("security_event") == "sign_in_failed"]
    assert len(events) == 4
    assert EMAIL not in log_capture.text
    assert GOOD_PASSWORD not in log_capture.text
    assert "not the password" not in log_capture.text


async def test_sign_in_rotates_the_session_and_discards_the_guest_session(
    database_settings: Settings,
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        guest_csrf = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        guest_cookie = client.cookies["eshop_session"]
        await sign_in(client)
        user_cookie = client.cookies["eshop_session"]
        assert user_cookie != guest_cookie
        assert (await client.get(f"{API}/csrf")).json()["csrf_token"] != guest_csrf
        replace_cookie(client, guest_cookie)
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False
        assert (await client.get(f"{API}/csrf")).json()["csrf_token"] != guest_csrf  # new guest


async def test_service_exposes_the_replaced_guest_session_for_cart_merge(
    database_settings: Settings,
) -> None:
    async with running_app(database_settings) as (app, client):
        await register(client)
        await client.get(f"{API}/csrf")
        guest = await app.state.auth.sessions.load(client.cookies["eshop_session"])
        assert guest is not None
        async with app.state.database.session() as db:
            service = AuthService(
                UsersService(db), app.state.auth.passwords, app.state.auth.sessions
            )
            result = await service.sign_in(email=EMAIL, password=GOOD_PASSWORD, previous=guest)
            again = await service.sign_in(
                email=EMAIL, password=GOOD_PASSWORD, previous=result.session.record
            )
        assert result.previous_guest_id_hash == guest.id_hash
        assert again.previous_guest_id_hash is None  # a signed-in session is not a guest cart


async def test_sign_out_clears_the_cookie_and_is_idempotent(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        await sign_in(client)
        token = client.cookies["eshop_session"]
        out = await client.post(f"{API}/sign-out")
        assert out.status_code == 204
        assert "max-age=0" in out.headers["set-cookie"].lower()
        replace_cookie(client, token)  # replay the old cookie
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False
        assert (await client.post(f"{API}/sign-out")).status_code == 204


async def test_password_change_revokes_every_session_and_issues_a_fresh_one(
    database_settings: Settings,
) -> None:
    new_password = "a brand new passphrase"
    async with (
        running_app(database_settings) as (_, first),
        running_app(database_settings) as (_, second),
    ):
        await register(first)
        await sign_in(first)
        await sign_in(second)
        old_cookie = first.cookies["eshop_session"]

        changed = await first.post(
            f"{API}/password",
            json={"current_password": GOOD_PASSWORD, "new_password": new_password},
        )
        assert changed.status_code == 204
        assert first.cookies["eshop_session"] != old_cookie
        assert (await first.get(f"{API}/session")).json()["authenticated"] is True
        assert (await second.get(f"{API}/session")).json()["authenticated"] is False
        replace_cookie(first, old_cookie)
        assert (await first.get(f"{API}/session")).json()["authenticated"] is False

        assert (await sign_in(second)).status_code == 401
        assert (await sign_in(second, password=new_password)).status_code == 200


async def test_password_change_failures(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        body = {"current_password": GOOD_PASSWORD, "new_password": "a brand new passphrase"}
        assert (await client.post(f"{API}/password", json=body)).status_code == 401  # signed out
        await client.get(f"{API}/csrf")
        assert (await client.post(f"{API}/password", json=body)).status_code == 401  # guest
        await register(client)
        await sign_in(client)
        wrong = await client.post(f"{API}/password", json={**body, "current_password": "wrong"})
        assert (wrong.status_code, wrong.json()["code"]) == (400, "invalid_current_password")
        weak = await client.post(f"{API}/password", json={**body, "new_password": "short"})
        assert (weak.status_code, weak.json()["code"]) == (422, "password_policy")
        assert (await client.get(f"{API}/session")).json()["authenticated"] is True
        assert (await sign_in(client)).status_code == 200  # old password unchanged


async def test_idle_timeout_ends_the_session(database_settings: Settings) -> None:
    clock = FakeClock()
    async with running_app(database_settings, clock) as (_, client):
        await register(client)
        await sign_in(client)
        clock.advance(minutes=29)
        assert (await client.get(f"{API}/session")).json()["authenticated"] is True
        clock.advance(minutes=31)
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False


async def test_sign_in_upgrades_an_outdated_hash(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
    stronger = PasswordHasher(time_cost=2, memory_cost=16, parallelism=1)
    assert stronger.check_needs_rehash(CHEAP_HASHER.hash("x"))
    app = create_app(database_settings, password_hasher=stronger)
    transport = httpx.ASGITransport(app=app)
    async with CsrfClient(transport=transport, base_url="http://test") as client:
        assert (await sign_in(client)).status_code == 200
    await app.state.database.dispose()
    await app.state.redis.close()
    with clean_tables.connect() as conn:
        stored = conn.execute(text("SELECT password_hash FROM users")).scalar_one()
    assert "m=16,t=2" in stored


async def test_redis_outage_returns_503_while_the_catalog_keeps_working(
    database_settings: Settings,
) -> None:
    unreachable = database_settings.model_copy(update={"redis_port": 1})
    async with running_app(unreachable) as (_, client):
        client.auto_csrf = False  # the token endpoint is down too
        assert (await client.get(f"{API}/session")).status_code == 200  # no cookie: no lookup
        csrf = await client.get(f"{API}/csrf")
        assert csrf.status_code == 503
        assert csrf.json()["code"] == "service_unavailable"
        assert csrf.headers["retry-after"] == "5"
        client.cookies.set("eshop_session", "some-token")
        assert (await sign_in(client)).status_code == 503
        assert (await client.get("/api/v1/categories")).status_code == 200
