"""TOTP enrollment API (SHOP-047): re-authentication, one-time secrets, storage and audit."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from tests.conftest import LogCapture
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import GOOD_PASSWORD, FakeClock, running_app
from tests.integration.mfa_support import (
    MFA,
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


@pytest.fixture(autouse=True)
async def _stores(clean_tables: Engine, live_redis: None, database_settings: Settings) -> None:
    await clear_redis(database_settings)


async def test_enrollment_returns_the_secret_once_and_activates_with_a_code(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock, enrolled=False) as (
        app,
        client,
        user_id,
        _,
        _,
    ):
        assert (await client.get(MFA)).json() == {
            "enabled": False,
            "enrollment_pending": False,
            "recovery_codes_remaining": 0,
        }
        wrong = await client.post(f"{MFA}/enroll", json={"password": "not the password!!"})
        assert (wrong.status_code, wrong.json()["code"]) == (400, "invalid_current_password")

        started = await client.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})
        body = started.json()
        secret = body["secret"]
        assert started.headers["cache-control"] == "no-store"
        assert body["otpauth_uri"].startswith("otpauth://totp/eShop_AI:root%40example.com?")
        assert f"secret={secret}" in body["otpauth_uri"]
        assert (await client.get(MFA)).json()["enrollment_pending"] is True

        bad = await client.post(f"{MFA}/confirm", json={"code": "000000"})
        assert (bad.status_code, bad.json()["code"]) == (400, "invalid_mfa_code")
        confirmed = await client.post(f"{MFA}/confirm", json={"code": code_for(secret, clock)})
        codes = confirmed.json()["recovery_codes"]
        assert len(codes) == len(set(codes)) == 10
        assert (await client.get(MFA)).json() == {
            "enabled": True,
            "enrollment_pending": False,
            "recovery_codes_remaining": 10,
        }
        again = await client.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})
        assert (again.status_code, again.json()["code"]) == (409, "mfa_already_enabled")
        assert secret not in (await client.get(MFA)).text

        await flush_audit(app)
        with clean_tables.connect() as conn:
            stored = conn.execute(
                text("SELECT secret_encrypted FROM user_mfa WHERE user_id = :u"), {"u": user_id}
            ).scalar_one()
            hashes = conn.execute(text("SELECT code_hash FROM mfa_recovery_codes")).scalars().all()
            audit = conn.execute(text("SELECT action, target_id, changes FROM audit_events")).all()
        assert secret not in stored
        assert len(hashes) == 10
        assert not {c.replace("-", "") for c in codes} & set(hashes)
        failed = ("auth.reauthentication_failed", "auth.mfa_failed")  # the refused attempts
        expected = [(action, str(user_id)) for action in (*failed, "mfa.enroll")]
        assert sorted((row.action, row.target_id) for row in audit) == sorted(expected)
        everything = str(audit) + log_capture.text
        assert secret not in everything
        assert not any(code in everything or code.replace("-", "") in everything for code in codes)


async def test_restarting_enrollment_replaces_the_pending_secret(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock, enrolled=False) as (
        _,
        client,
        _,
        _,
        _,
    ):
        first = (await client.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})).json()
        second = (await client.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})).json()
        assert first["secret"] != second["secret"]
        stale = await client.post(f"{MFA}/confirm", json={"code": code_for(first["secret"], clock)})
        assert stale.status_code == 400
        ok = await client.post(f"{MFA}/confirm", json={"code": code_for(second["secret"], clock)})
        assert ok.status_code == 200


async def test_confirm_without_enrollment_and_status_for_everyone_else(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock, enrolled=False) as (
        _,
        admin,
        _,
        _,
        _,
    ):
        missing = await admin.post(f"{MFA}/confirm", json={"code": "123456"})
        assert (missing.status_code, missing.json()["code"]) == (409, "mfa_enrollment_not_started")
        disable = await admin.post(f"{MFA}/recovery-codes", json={"code": "000000"})
        assert disable.status_code == 409  # MFA is not enabled
    settings = with_mfa_key(database_settings)
    async with signed_in(settings, clean_tables, "cust@example.com", role=None) as (_, cust, _):
        for method, url in (("GET", MFA), ("POST", f"{MFA}/recovery-codes")):
            assert (
                await cust.request(
                    method, url, json=None if method == "GET" else {"code": "000000"}
                )
            ).status_code == 403
        enrol = await cust.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})
        assert enrol.status_code == 403
    async with running_app(settings) as (_, anonymous):
        assert (await anonymous.get(MFA)).status_code == 401
        assert (await anonymous.post(f"{MFA}/enroll", json={"password": "x"})).status_code == 401


async def test_without_an_encryption_key_mfa_refuses_with_a_clear_error(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables) as (_, admin, _):
        response = await admin.post(f"{MFA}/enroll", json={"password": GOOD_PASSWORD})
        assert (response.status_code, response.json()["code"]) == (503, "mfa_not_configured")


async def test_activating_mfa_signs_out_every_other_session(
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
        async with fresh_client(app) as other:
            assert (await start_sign_in(other)).json()["mfa_required"] is False
            assert (await other.get("/api/v1/auth/session")).json()["authenticated"] is True
            await enroll(admin, clock)
            assert (await other.get("/api/v1/auth/session")).json()["authenticated"] is False
        assert (await admin.get("/api/v1/auth/session")).json()["authenticated"] is True
