"""Recent re-authentication, MFA disable and recovery regeneration (SHOP-047)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.integration.admin_support import ADMIN, count, signed_in, user_id_of
from tests.integration.auth_support import GOOD_PASSWORD, FakeClock, register
from tests.integration.mfa_support import (
    MFA,
    REAUTH,
    clear_redis,
    code_for,
    enroll,
    fresh_client,
    staff_with_mfa,
    start_sign_in,
    with_mfa_key,
)
from tests.integration.security_audit_support import flush_audit

pytestmark = pytest.mark.anyio
EXPIRED = "reauthentication_required"


@pytest.fixture(autouse=True)
async def _stores(clean_tables: Engine, live_redis: None, database_settings: Settings) -> None:
    await clear_redis(database_settings)


async def target_user(app: object, engine: Engine, email: str = "bob@example.com") -> int:
    async with fresh_client(app) as client:  # type: ignore[arg-type]
        await register(client, email)
    return user_id_of(engine, email)


def role_count(engine: Engine) -> int:
    return count(engine, "SELECT count(*) FROM user_roles")


async def test_sensitive_admin_changes_need_a_recent_check_and_nothing_changes_without_it(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock, enrolled=False) as (
        app,
        admin,
        _,
        _,
        _,
    ):
        bob = await target_user(app, clean_tables)
        grant = f"{ADMIN}/users/{bob}/roles/administrator"
        assert (await admin.put(grant)).status_code == 200  # fresh from sign-in
        clock.advance(minutes=11)
        before = role_count(clean_tables)
        for method, url in (
            ("DELETE", grant),
            ("POST", f"{ADMIN}/customers/{bob}/disable"),
            ("PUT", f"{ADMIN}/users/{bob}/roles/administrator"),
        ):
            response = await admin.request(method, url)
            assert (response.status_code, response.json()["code"]) == (403, EXPIRED), url
        assert role_count(clean_tables) == before  # the revoke did not happen
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200  # reads need nothing

        wrong = await admin.post(REAUTH, json={"password": "not the password!!"})
        assert (wrong.status_code, wrong.json()["code"]) == (400, "invalid_current_password")
        assert (await admin.delete(grant)).status_code == 403
        assert (await admin.post(REAUTH, json={"password": GOOD_PASSWORD})).status_code == 204
        assert (await admin.delete(grant)).status_code == 200
        assert (await admin.post(f"{ADMIN}/customers/{bob}/disable")).status_code == 200
        clock.advance(minutes=11)
        assert (await admin.put(grant)).status_code == 403  # the window expires again


async def test_the_window_is_configurable_and_the_body_must_pick_one_proof(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    short = database_settings.model_copy(update={"reauth_window_minutes": 1})
    async with staff_with_mfa(short, clean_tables, clock, enrolled=False) as (app, admin, _, _, _):
        bob = await target_user(app, clean_tables)
        clock.advance(minutes=2)
        grant = await admin.put(f"{ADMIN}/users/{bob}/roles/administrator")
        assert grant.status_code == 403
        for body in ({}, {"password": GOOD_PASSWORD, "code": "123456"}, {"extra": 1}):
            assert (await admin.post(REAUTH, json=body)).status_code == 422


async def test_a_totp_or_recovery_code_also_counts_and_cannot_be_replayed(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (
        app,
        admin,
        _,
        secret,
        codes,
    ):
        bob = await target_user(app, clean_tables)
        grant = f"{ADMIN}/users/{bob}/roles/administrator"
        clock.advance(minutes=11)
        assert (await admin.put(grant)).status_code == 403
        code = code_for(secret, clock)
        assert (await admin.post(REAUTH, json={"code": code})).status_code == 204
        assert (await admin.put(grant)).status_code == 200
        clock.advance(minutes=11)
        replay = await admin.post(REAUTH, json={"code": code})
        assert (replay.status_code, replay.json()["code"]) == (400, "invalid_mfa_code")
        assert (await admin.post(REAUTH, json={"code": codes[0]})).status_code == 204
        assert (await admin.post(REAUTH, json={"code": codes[0]})).status_code == 400


async def test_disabling_mfa_needs_recent_check_password_and_a_current_code(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (
        app,
        admin,
        _,
        secret,
        _,
    ):
        clock.advance(minutes=11)
        body = {"password": GOOD_PASSWORD, "code": code_for(secret, clock)}
        stale = await admin.post(f"{MFA}/disable", json=body)
        assert (stale.status_code, stale.json()["code"]) == (403, EXPIRED)
        assert (await admin.post(REAUTH, json={"password": GOOD_PASSWORD})).status_code == 204
        wrong_code = await admin.post(
            f"{MFA}/disable", json={"password": GOOD_PASSWORD, "code": "000000"}
        )
        assert (wrong_code.status_code, wrong_code.json()["code"]) == (400, "invalid_mfa_code")
        wrong_password = await admin.post(
            f"{MFA}/disable", json={"password": "not the password!!", "code": body["code"]}
        )
        assert wrong_password.status_code == 400
        assert (await admin.get(MFA)).json()["enabled"] is True
        assert (await admin.post(f"{MFA}/disable", json=body)).status_code == 204
        assert (await admin.get(MFA)).json()["enabled"] is False
        assert count(clean_tables, "SELECT count(*) FROM mfa_recovery_codes") == 0
        await flush_audit(app)
        with clean_tables.connect() as conn:
            actions = conn.execute(text("SELECT action FROM audit_events")).scalars().all()
        refused = ["auth.mfa_failed", "auth.reauthentication_failed"]  # the refused attempts
        assert sorted(actions) == [*refused, "mfa.disable", "mfa.enroll"]
        async with fresh_client(app) as client:  # sign-in no longer asks for a code
            assert (await start_sign_in(client)).json()["mfa_required"] is False
        again = await admin.post(f"{MFA}/disable", json=body)
        assert again.status_code in (400, 409)


async def test_regenerating_recovery_codes_needs_a_second_factor_and_replaces_the_old_ones(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (
        app,
        admin,
        _,
        secret,
        old_codes,
    ):
        clock.advance(minutes=11)
        stale = await admin.post(f"{MFA}/recovery-codes", json={"code": code_for(secret, clock)})
        assert (stale.status_code, stale.json()["code"]) == (403, EXPIRED)
        assert (await admin.post(REAUTH, json={"password": GOOD_PASSWORD})).status_code == 204
        # Password-only re-authentication is not enough: a code is required.
        assert (await admin.post(f"{MFA}/recovery-codes")).status_code == 422
        assert (await admin.post(f"{MFA}/recovery-codes", json={})).status_code == 422
        bad = await admin.post(f"{MFA}/recovery-codes", json={"code": "000000"})
        assert (bad.status_code, bad.json()["code"]) == (400, "invalid_mfa_code")
        assert (await admin.get(MFA)).json()["recovery_codes_remaining"] == 10  # nothing changed
        code = code_for(secret, clock)
        fresh = await admin.post(f"{MFA}/recovery-codes", json={"code": code})
        new_codes = fresh.json()["recovery_codes"]
        assert fresh.headers["cache-control"] == "no-store"
        assert len(new_codes) == 10
        assert not set(new_codes) & set(old_codes)
        replay = await admin.post(f"{MFA}/recovery-codes", json={"code": code})
        assert (replay.status_code, replay.json()["code"]) == (400, "invalid_mfa_code")
        assert (await admin.get(MFA)).json()["recovery_codes_remaining"] == 10
        async with fresh_client(app) as client:
            await start_sign_in(client)
            old = await client.post(f"{MFA}/verify", json={"code": old_codes[0]})
            assert old.status_code == 401
            ok = await client.post(f"{MFA}/verify", json={"code": new_codes[0]})
            assert ok.status_code == 200
        with clean_tables.connect() as conn:
            audit = conn.execute(text("SELECT action, changes FROM audit_events")).all()
        rows = [(r.action, str(r.changes)) for r in audit]
        assert ("mfa.recovery_regenerate", "{'codes_issued': {'after': 10}}") in rows
        assert not any(c in text_ for _, text_ in rows for c in new_codes)


async def test_regenerating_with_a_recovery_code_consumes_it_and_revokes_other_sessions(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (
        app,
        admin,
        _,
        _,
        codes,
    ):
        async with fresh_client(app) as other:
            await start_sign_in(other)
            assert (await other.post(f"{MFA}/verify", json={"code": codes[1]})).status_code == 200
            assert (await other.get(f"{ADMIN}/audit")).status_code == 200
            done = await admin.post(f"{MFA}/recovery-codes", json={"code": codes[0]})
            assert done.status_code == 200
            assert (await other.get(f"{ADMIN}/audit")).status_code == 401  # revoked
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200  # the caller stays
        assert (await admin.get(MFA)).json()["recovery_codes_remaining"] == 10
        again = await admin.post(f"{MFA}/recovery-codes", json={"code": codes[0]})
        assert again.status_code == 400  # the old codes are gone


async def test_regeneration_attempts_share_the_verify_limits(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    limited = database_settings.model_copy(update={"rate_limit_signin_per_minute": 3})
    async with staff_with_mfa(limited, clean_tables, clock) as (_, admin, _, _, _):
        statuses = [
            (await admin.post(f"{MFA}/recovery-codes", json={"code": "000000"})).status_code
            for _ in range(4)
        ]
        assert statuses == [400, 400, 400, 429]


async def test_admin_mfa_required_limits_staff_without_mfa_to_enrollment(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    required = with_mfa_key(database_settings, admin_mfa_required=True)
    async with signed_in(required, clean_tables, clock=clock) as (_, admin, _):
        for url in (f"{ADMIN}/audit", f"{ADMIN}/users"):
            blocked = await admin.get(url)
            assert (blocked.status_code, blocked.json()["code"]) == (403, "mfa_enrollment_required")
        assert (await admin.get(MFA)).json()["enabled"] is False  # enrollment stays reachable
        await enroll(admin, clock)
        assert (await admin.get(f"{ADMIN}/audit")).status_code == 200
