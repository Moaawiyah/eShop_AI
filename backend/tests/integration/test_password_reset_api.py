"""Password reset (FR-AUTH-009, SHOP-057): single use, expiry, hashed storage, no enumeration."""

from __future__ import annotations

import secrets

import httpx2 as httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.integrations.mail.memory import MemoryEmailSender
from tests.conftest import LogCapture
from tests.integration.admin_support import ROOT_EMAIL, count, grant_sql
from tests.integration.auth_support import (
    API,
    GOOD_PASSWORD,
    FakeClock,
    register,
    running_app,
    sign_in,
)
from tests.integration.reset_support import (
    CONFIRM,
    NEW_PASSWORD,
    REQUEST,
    deliver_pending,
    reset_settings,
    table_text,
    token_from,
)

pytestmark = pytest.mark.anyio
EMAIL = "ada@example.com"
VOLATILE = {"x-request-id", "date"}


@pytest.fixture(autouse=True)
def _stores(clean_tables: Engine, live_redis: None) -> None:
    """Every test here needs the emptied PostgreSQL test database and Redis."""


def stable(response: httpx.Response) -> tuple[int, dict[str, str], str]:
    headers = {k: v for k, v in response.headers.items() if k not in VOLATILE}
    return (
        response.status_code,
        headers,
        response.text.replace(response.headers.get("x-request-id", "-"), "<id>"),
    )


async def issue_token(
    settings: Settings, client: httpx.AsyncClient, app: object, clock: FakeClock
) -> str:
    """Request a reset for Ada and read the token from the delivered email."""
    sender = MemoryEmailSender()
    assert (await client.post(REQUEST, json={"email": EMAIL})).status_code == 202
    await deliver_pending(settings, app.state.database.sessions, sender, clock.now)  # type: ignore[attr-defined]
    return token_from(sender)


async def test_full_reset_flow(database_settings: Settings, clean_tables: Engine) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    sender = MemoryEmailSender()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        assert (await sign_in(client)).status_code == 200  # a session that must die
        other = await client.get(f"{API}/session")
        assert other.json()["authenticated"] is True
        assert (await client.post(REQUEST, json={"email": EMAIL})).status_code == 202
        await deliver_pending(settings, app.state.database.sessions, sender, clock.now)
        assert [m.to for m in sender.sent] == [EMAIL]
        assert sender.sent[0].subject == "Reset your eShop password"
        token = token_from(sender)

        done = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert done.status_code == 204
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False
        assert (await sign_in(client, password=GOOD_PASSWORD)).status_code == 401
        assert (await sign_in(client, password=NEW_PASSWORD)).status_code == 200
        inbox = (await client.get("/api/v1/me/notifications")).json()
        assert [i["title"] for i in inbox["items"]] == ["Your eShop password was changed"]
        assert inbox["unread_count"] == 1
        await deliver_pending(settings, app.state.database.sessions, sender, clock.now)
        assert sender.sent[-1].subject == "Your eShop password was changed"


async def test_the_token_is_single_use(database_settings: Settings, clean_tables: Engine) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        body = {"token": token, "new_password": NEW_PASSWORD}
        assert (await client.post(CONFIRM, json=body)).status_code == 204
        again = await client.post(CONFIRM, json={**body, "new_password": "another passphrase 77"})
        assert again.status_code == 400
        assert again.json()["code"] == "invalid_reset_token"
        assert (await sign_in(client, password=NEW_PASSWORD)).status_code == 200


async def test_the_token_expires(database_settings: Settings, clean_tables: Engine) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        clock.advance(minutes=31)
        expired = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert expired.status_code == 400
        assert (await sign_in(client, password=GOOD_PASSWORD)).status_code == 200


async def test_the_token_is_valid_until_the_limit(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        clock.advance(minutes=29)
        ok = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert ok.status_code == 204


async def test_a_newer_request_supersedes_the_older_token(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        first = await issue_token(settings, client, app, clock)
        second = await issue_token(settings, client, app, clock)
        assert first != second
        body = {"new_password": NEW_PASSWORD}
        assert (await client.post(CONFIRM, json={"token": first, **body})).status_code == 400
        assert (await client.post(CONFIRM, json={"token": second, **body})).status_code == 204


async def test_only_the_hash_is_stored_and_logs_hold_no_token(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        for table in ("password_reset_tokens", "notifications", "jobs"):
            assert token not in table_text(clean_tables, table), table
        with clean_tables.connect() as conn:
            stored = conn.execute(text("SELECT token_hash FROM password_reset_tokens")).scalar_one()
        assert len(stored) == 64
        assert stored != token
        await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert token not in log_capture.text
        assert NEW_PASSWORD not in log_capture.text


async def test_the_password_policy_applies_and_the_token_survives_a_rejection(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        for password, violation in (
            ("short", "too_short"),
            ("password1234", "common"),
            ("x" * 129, "too_long"),
            (EMAIL, "same_as_email"),
        ):
            rejected = await client.post(CONFIRM, json={"token": token, "new_password": password})
            assert rejected.status_code == 422, password
            assert rejected.json()["code"] == "password_policy", violation
        assert (await sign_in(client, password=GOOD_PASSWORD)).status_code == 200
        ok = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert ok.status_code == 204
        with clean_tables.connect() as conn:
            hashed = conn.execute(text("SELECT password_hash FROM users")).scalar_one()
        assert hashed.startswith("$argon2id$")


async def test_unknown_malformed_and_missing_tokens_are_rejected(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings)
    async with running_app(settings) as (_, client):
        for token in ("A" * 43, "x" * 20):
            r = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
            assert (r.status_code, r.json()["code"]) == (400, "invalid_reset_token")
        for body in (
            {},
            {"token": "short", "new_password": NEW_PASSWORD},
            {"token": "a b" * 9, "new_password": "x"},
        ):
            assert (await client.post(CONFIRM, json=body)).status_code == 422


async def test_responses_are_identical_for_known_unknown_staff_and_inactive_accounts(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings)
    async with running_app(settings) as (_, client):
        await register(client, EMAIL)
        await register(client, ROOT_EMAIL)
        grant_sql(clean_tables, ROOT_EMAIL)
        await register(client, "gone@example.com")
        with clean_tables.begin() as conn:
            conn.execute(
                text("UPDATE users SET is_active = false WHERE email = 'gone@example.com'")
            )
        seen = [
            stable(await client.post(REQUEST, json={"email": address}))
            for address in (
                EMAIL,
                "nobody@example.com",
                ROOT_EMAIL,
                "gone@example.com",
                "ADA@Example.com",
            )
        ]
        assert all(item == seen[0] for item in seen)
        assert seen[0][0] == 202
        assert count(clean_tables, "SELECT count(*) FROM password_reset_tokens") == 2  # Ada twice
        assert count(clean_tables, "SELECT count(*) FROM notifications") == 2


async def test_back_office_accounts_cannot_reset_by_email(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client, ROOT_EMAIL)
        token = await issue_token_for(settings, client, app, clock)  # while still a customer
        grant_sql(clean_tables, ROOT_EMAIL)  # a role granted after the request
        r = await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})
        assert r.status_code == 400
        assert (await sign_in(client, ROOT_EMAIL, GOOD_PASSWORD)).status_code == 200


async def issue_token_for(
    settings: Settings, client: httpx.AsyncClient, app: object, clock: FakeClock
) -> str:
    sender = MemoryEmailSender()
    await client.post(REQUEST, json={"email": ROOT_EMAIL})
    await deliver_pending(settings, app.state.database.sessions, sender, clock.now)  # type: ignore[attr-defined]
    return token_from(sender)


async def test_nothing_happens_while_notifications_are_disabled(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings, feature_notifications=False)
    async with running_app(settings) as (_, client):
        await register(client)
        assert (await client.post(REQUEST, json={"email": EMAIL})).status_code == 202
        assert count(clean_tables, "SELECT count(*) FROM password_reset_tokens") == 0
        r = await client.post(CONFIRM, json={"token": "A" * 43, "new_password": NEW_PASSWORD})
        assert r.status_code == 400


async def test_without_a_sealing_key_the_response_is_the_same_and_nothing_is_stored(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings, notification_encryption_key=SecretStr(""))
    async with running_app(settings) as (_, client):
        await register(client)
        unknown = await client.post(REQUEST, json={"email": "nobody@example.com"})
        known = await client.post(REQUEST, json={"email": EMAIL})
        assert stable(known)[::2] == stable(unknown)[::2]
        assert count(clean_tables, "SELECT count(*) FROM password_reset_tokens") == 0
        assert count(clean_tables, "SELECT count(*) FROM notifications") == 0


async def test_requests_are_rate_limited_per_address_and_unknown_addresses_count_too(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings, rate_limit_password_reset_account_per_hour=2)
    unique = secrets.token_hex(6)  # Redis counters outlive the test: never reuse an address
    async with running_app(settings) as (_, client):
        for address in (f"known-{unique}@example.com", f"unknown-{unique}@example.com"):
            statuses = [
                (await client.post(REQUEST, json={"email": address})).status_code for _ in range(3)
            ]
            assert statuses == [202, 202, 429], address
        limited = await client.post(REQUEST, json={"email": f"known-{unique}@example.com"})
        assert int(limited.headers["retry-after"]) > 0
        assert limited.json()["code"] == "rate_limited"
        assert (
            await client.post(REQUEST, json={"email": f"other-{unique}@example.com"})
        ).status_code == 202


async def test_requests_are_rate_limited_per_client_address(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings, rate_limit_password_reset_ip_per_hour=2)
    async with running_app(settings) as (_, client):
        statuses = [
            (await client.post(REQUEST, json={"email": f"ip-rl-{n}@example.com"})).status_code
            for n in range(3)
        ]
        assert statuses == [202, 202, 429]


async def test_confirm_attempts_are_rate_limited(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings, rate_limit_signin_per_minute=2)
    async with running_app(settings) as (_, client):
        body = {"token": "A" * 43, "new_password": NEW_PASSWORD}
        statuses = [(await client.post(CONFIRM, json=body)).status_code for _ in range(3)]
        assert statuses == [400, 400, 429]


async def test_csrf_is_required_on_both_endpoints(
    database_settings: Settings, clean_tables: Engine
) -> None:
    settings = reset_settings(database_settings)
    async with running_app(settings) as (_, client):
        client.auto_csrf = False
        for url, body in (
            (REQUEST, {"email": EMAIL}),
            (CONFIRM, {"token": "A" * 43, "new_password": NEW_PASSWORD}),
        ):
            r = await client.post(url, json=body)
            assert (r.status_code, r.json()["code"]) == (403, "csrf_failed")


async def test_unknown_fields_and_bad_emails_are_rejected(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(reset_settings(database_settings)) as (_, client):
        assert (await client.post(REQUEST, json={"email": "not-an-email"})).status_code == 422
        assert (await client.post(REQUEST, json={"email": EMAIL, "x": 1})).status_code == 422


async def test_a_session_store_outage_fails_the_reset_without_consuming_the_token(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.modules.auth.sessions import SessionStore

    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        real = SessionStore.revoke_user

        async def broken(self: SessionStore, user_id: int) -> int:
            raise RedisConnectionError("down")

        monkeypatch.setattr(SessionStore, "revoke_user", broken)
        body = {"token": token, "new_password": NEW_PASSWORD}
        failed = await client.post(CONFIRM, json=body)
        assert failed.status_code == 503
        with clean_tables.connect() as conn:
            used = conn.execute(text("SELECT used_at FROM password_reset_tokens")).scalars().all()
        assert used == [None]  # token not consumed
        monkeypatch.setattr(SessionStore, "revoke_user", real)
        assert (await sign_in(client, password=GOOD_PASSWORD)).status_code == 200  # unchanged
        assert (await client.post(CONFIRM, json=body)).status_code == 204  # token still valid


async def test_a_failed_post_commit_revocation_is_covered_by_a_durable_job(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis.exceptions import ConnectionError as RedisConnectionError

    from app.handlers import build_registry
    from app.modules.auth.sessions import SessionStore
    from app.platform.jobs import JobContext

    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        real, calls = SessionStore.revoke_user, []

        async def flaky(self: SessionStore, user_id: int) -> int:
            calls.append(user_id)
            if len(calls) > 1:  # the post-commit call fails; the pre-commit one succeeded
                raise RedisConnectionError("down")
            return await real(self, user_id)

        monkeypatch.setattr(SessionStore, "revoke_user", flaky)
        body = {"token": token, "new_password": NEW_PASSWORD}
        assert (await client.post(CONFIRM, json=body)).status_code == 204
        assert len(calls) == 2
        with clean_tables.connect() as conn:
            jobs = conn.execute(
                text(
                    "SELECT payload, status FROM jobs WHERE job_type = 'auth.revoke_user_sessions'"
                )
            ).all()
        assert len(jobs) == 1
        assert jobs[0][1] == "queued"
        monkeypatch.setattr(SessionStore, "revoke_user", real)
        # a session that slipped in between the first revocation and the commit
        assert (await sign_in(client, password=NEW_PASSWORD)).status_code == 200
        assert (await client.get(f"{API}/session")).json()["authenticated"] is True
        registry = build_registry(settings, app.state.database, app.state.redis)
        handler = registry.get("auth.revoke_user_sessions")
        assert handler is not None
        result = await handler(JobContext(1, "auth.revoke_user_sessions", dict(jobs[0][0]), 1, "c"))
        assert result is not None
        assert result.summary == {"sessions_revoked": 1}
        assert (await client.get(f"{API}/session")).json()["authenticated"] is False
