"""CSRF on the real auth endpoints with Redis sessions (SHOP-032, AC-002)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.conftest import LogCapture
from tests.integration.auth_support import API, GOOD_PASSWORD, register, running_app, sign_in

pytestmark = pytest.mark.anyio
ALLOWED = "http://localhost:3000"
BODY = {"email": "ada@example.com", "display_name": "Ada", "password": GOOD_PASSWORD}


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


async def test_every_auth_post_is_protected(
    database_settings: Settings, log_capture: LogCapture
) -> None:
    async with running_app(database_settings) as (_, client):
        client.auto_csrf = False
        posts = {
            "register": BODY,
            "sign-in": {"email": BODY["email"], "password": GOOD_PASSWORD},
            "sign-out": None,
            "password": {"current_password": GOOD_PASSWORD, "new_password": "x" * 14},
        }
        for name, body in posts.items():
            no_session = await client.post(f"{API}/{name}", json=body)
            assert (no_session.status_code, no_session.json()["code"]) == (403, "csrf_failed")
        await client.get(f"{API}/csrf")  # guest session without a token header
        for name, body in posts.items():
            missing = await client.post(f"{API}/{name}", json=body)
            wrong = await client.post(f"{API}/{name}", json=body, headers={"X-CSRF-Token": "bad"})
            assert (missing.status_code, wrong.status_code) == (403, 403)
        reasons = {
            r["reason"] for r in log_capture.records if r.get("security_event") == "csrf_failed"
        }
        assert reasons == {"no_session", "missing_token", "invalid_token"}
        assert (await client.get(f"{API}/session")).status_code == 200  # safe method


async def test_valid_token_is_accepted(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        client.auto_csrf = False
        token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        response = await client.post(f"{API}/register", json=BODY, headers={"X-CSRF-Token": token})
        assert response.status_code == 202


async def test_a_token_from_another_session_is_rejected(database_settings: Settings) -> None:
    async with (
        running_app(database_settings) as (_, mine),
        running_app(database_settings) as (_, theirs),
    ):
        mine.auto_csrf = False
        await mine.get(f"{API}/csrf")
        other_token = (await theirs.get(f"{API}/csrf")).json()["csrf_token"]
        response = await mine.post(
            f"{API}/register", json=BODY, headers={"X-CSRF-Token": other_token}
        )
        assert response.status_code == 403


async def test_token_rotates_with_the_session_on_sign_in(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        client.auto_csrf = False
        guest_token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        credentials = {"email": BODY["email"], "password": GOOD_PASSWORD}
        signed = await client.post(
            f"{API}/sign-in", json=credentials, headers={"X-CSRF-Token": guest_token}
        )
        assert signed.status_code == 200
        stale = await client.post(f"{API}/sign-out", headers={"X-CSRF-Token": guest_token})
        assert (stale.status_code, stale.json()["code"]) == (403, "csrf_failed")
        fresh = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        assert fresh != guest_token
        out = await client.post(f"{API}/sign-out", headers={"X-CSRF-Token": fresh})
        assert out.status_code == 204


async def test_origin_and_referer_checks_run_before_the_token(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        token = (await client.get(f"{API}/csrf")).json()["csrf_token"]
        headers = {"X-CSRF-Token": token}
        evil = await client.post(
            f"{API}/register", json=BODY, headers={**headers, "Origin": "https://evil.example"}
        )
        assert (evil.status_code, evil.json()["code"]) == (403, "origin_not_allowed")
        evil_referer = await client.post(
            f"{API}/register", json=BODY, headers={**headers, "Referer": "https://evil.example/x"}
        )
        assert evil_referer.json()["code"] == "origin_not_allowed"
        via_referer = await client.post(
            f"{API}/register", json=BODY, headers={**headers, "Referer": f"{ALLOWED}/sign-up"}
        )
        assert via_referer.status_code == 202
        same_origin = await client.post(
            f"{API}/register", json=BODY, headers={**headers, "Origin": ALLOWED}
        )
        assert same_origin.status_code == 202


async def test_sign_in_still_works_through_the_protected_flow(database_settings: Settings) -> None:
    async with running_app(database_settings) as (_, client):
        await register(client)
        assert (await sign_in(client)).status_code == 200
