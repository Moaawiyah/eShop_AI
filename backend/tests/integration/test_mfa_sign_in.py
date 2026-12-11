"""Sign-in with TOTP MFA (SHOP-047): challenge, verify, replay, recovery codes, limits, races."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.auth.mfa_repository import MfaRepository
from app.modules.auth.mfa_service import MfaService
from tests.conftest import LogCapture
from tests.integration.admin_support import ADMIN, ROOT_EMAIL, grant_sql
from tests.integration.auth_support import API, GOOD_PASSWORD, FakeClock, register, sign_in
from tests.integration.mfa_support import (
    MFA,
    clear_redis,
    code_for,
    fresh_client,
    staff_with_mfa,
    start_sign_in,
)

pytestmark = pytest.mark.anyio
SESSION = f"{API}/session"
VERIFY = f"{MFA}/verify"


@pytest.fixture(autouse=True)
async def _stores(clean_tables: Engine, live_redis: None, database_settings: Settings) -> None:
    await clear_redis(database_settings)


async def test_a_correct_password_alone_does_not_create_a_session(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, _, _):  # noqa: SIM117 - the inner client needs `app`
        async with fresh_client(app) as client:
            response = await start_sign_in(client)
            assert response.status_code == 200
            assert response.json() == {"user": None, "mfa_required": True}
            cookies = {c.name for c in client.cookies.jar}
            assert "eshop_mfa_pending" in cookies
            assert (await client.get(SESSION)).json()["authenticated"] is False
            assert (await client.get(f"{ADMIN}/audit")).status_code == 401


async def test_a_valid_code_completes_the_sign_in_and_rotates_the_session(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)  # the enrollment code's step is already used
        async with fresh_client(app) as client:
            await client.get(f"{API}/csrf")  # the guest session sign-in replaces
            guest = client.cookies.get("eshop_session")
            await start_sign_in(client)
            done = await client.post(VERIFY, json={"code": code_for(secret, clock)})
            assert done.status_code == 200
            assert done.json()["user"]["email"] == ROOT_EMAIL
            assert client.cookies.get("eshop_session") not in (None, guest)
            assert "eshop_mfa_pending" not in {c.name for c in client.cookies.jar}
            assert (await client.get(SESSION)).json()["authenticated"] is True
            assert (await client.get(f"{ADMIN}/audit")).status_code == 200
            # The challenge is single use.
            again = await client.post(VERIFY, json={"code": code_for(secret, clock, 1)})
            assert (again.status_code, again.json()["code"]) == (401, "mfa_challenge_expired")


async def test_wrong_codes_fail_without_burning_the_challenge(
    database_settings: Settings, clean_tables: Engine, log_capture: LogCapture
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)
        async with fresh_client(app) as client:
            await start_sign_in(client)
            wrong = await client.post(VERIFY, json={"code": "000000"})
            assert (wrong.status_code, wrong.json()["code"]) == (401, "invalid_mfa_code")
            assert (await client.get(SESSION)).json()["authenticated"] is False
            ok = await client.post(VERIFY, json={"code": code_for(secret, clock)})
            assert ok.status_code == 200
    events = [r for r in log_capture.records if r.get("security_event") == "mfa_failed"]
    assert len(events) == 1
    assert "000000" not in log_capture.text
    assert secret not in log_capture.text


async def test_the_pending_state_expires_and_requires_the_cookie(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)
        async with fresh_client(app) as client:
            await start_sign_in(client)
            clock.advance(minutes=6)
            late = await client.post(VERIFY, json={"code": code_for(secret, clock)})
            assert (late.status_code, late.json()["code"]) == (401, "mfa_challenge_expired")
        async with fresh_client(app) as nobody:
            assert (await nobody.post(VERIFY, json={"code": "123456"})).status_code == 401


async def test_a_totp_code_cannot_be_replayed_but_the_next_step_works(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)
        code = code_for(secret, clock)
        async with fresh_client(app) as first:
            await start_sign_in(first)
            assert (await first.post(VERIFY, json={"code": code})).status_code == 200
        async with fresh_client(app) as second:
            await start_sign_in(second)
            replay = await second.post(VERIFY, json={"code": code})
            assert replay.status_code == 401  # same step
            earlier = await second.post(VERIFY, json={"code": code_for(secret, clock, -1)})
            assert earlier.status_code == 401  # an earlier step is rejected too
            later = await second.post(VERIFY, json={"code": code_for(secret, clock, 1)})
            assert later.status_code == 200


async def test_recovery_codes_work_once_and_ignore_formatting(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, admin, _, _, codes):
        async with fresh_client(app) as client:
            await start_sign_in(client)
            spaced = codes[0].lower().replace("-", " ")
            assert (await client.post(VERIFY, json={"code": spaced})).status_code == 200
            assert (await admin.get(MFA)).json()["recovery_codes_remaining"] == 9
        async with fresh_client(app) as again:
            await start_sign_in(again)
            assert (await again.post(VERIFY, json={"code": codes[0]})).status_code == 401
            assert (await again.post(VERIFY, json={"code": codes[1]})).status_code == 200


async def test_codes_are_consumed_exactly_once_under_concurrency(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (
        app,
        _,
        user_id,
        secret,
        codes,
    ):
        clock.advance(seconds=31)
        components = app.state.auth
        pooled = database_settings.model_copy(update={"database_pool_size": 12})
        database = Database(pooled)
        try:

            async def attempt(code: str) -> bool:
                async with database.session() as db:
                    mfa = MfaService(
                        MfaRepository(db), components.secret_box, components.sessions.now
                    )
                    return await mfa.check_code(user_id, code)

            totp_code = code_for(secret, clock)
            results = await asyncio.gather(*(attempt(totp_code) for _ in range(8)))
            assert results.count(True) == 1
            results = await asyncio.gather(*(attempt(codes[2]) for _ in range(8)))
            assert results.count(True) == 1
        finally:
            await database.dispose()


async def test_verify_attempts_are_limited_per_user_and_per_address(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    limited = database_settings.model_copy(update={"rate_limit_signin_per_minute": 3})
    async with staff_with_mfa(limited, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)
        async with fresh_client(app) as one, fresh_client(app) as two, fresh_client(app) as three:
            for client in (one, two, three):
                await start_sign_in(client)
            for client in (one, one, two):  # three failures for the user, spread over two IPs
                assert (await client.post(VERIFY, json={"code": "000000"})).status_code == 401
            blocked = await three.post(VERIFY, json={"code": code_for(secret, clock)})
            assert blocked.status_code == 429  # another address, same user
            assert int(blocked.headers["retry-after"]) >= 1
        async with fresh_client(app) as flood:  # one address, no challenge at all
            codes = [
                (await flood.post(VERIFY, json={"code": "000000"})).status_code for _ in range(4)
            ]
            assert codes == [401, 401, 401, 429]


async def test_the_password_step_keeps_its_own_sign_in_limits(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    limited = database_settings.model_copy(update={"rate_limit_signin_per_minute": 3})
    async with staff_with_mfa(limited, clean_tables, clock) as (app, _, _, _, _):  # noqa: SIM117 - the inner client needs `app`
        async with fresh_client(app) as client:
            wrong = [
                (await sign_in(client, ROOT_EMAIL, "wrong password!")).status_code for _ in range(3)
            ]
            assert wrong == [401, 401, 401]
            assert (await sign_in(client, ROOT_EMAIL, "wrong password!")).status_code == 429


async def test_a_password_change_between_password_and_code_invalidates_the_sign_in(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, admin, _, secret, _):
        clock.advance(seconds=31)
        async with fresh_client(app) as client:
            await start_sign_in(client)
            body = {
                "current_password": GOOD_PASSWORD,
                "new_password": "a different long passphrase 42",
            }
            assert (await admin.post(f"{API}/password", json=body)).status_code == 204
            await client.post(VERIFY, json={"code": code_for(secret, clock)})
            assert (await client.get(SESSION)).json()["authenticated"] is False


async def test_an_account_disabled_after_the_password_step_cannot_finish(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)
        async with fresh_client(app) as client:
            await start_sign_in(client)
            with clean_tables.begin() as conn:
                conn.execute(text("UPDATE users SET is_active = false"))
            done = await client.post(VERIFY, json={"code": code_for(secret, clock)})
            assert (done.status_code, done.json()["code"]) == (401, "mfa_challenge_expired")


async def test_customers_and_staff_without_mfa_sign_in_as_before(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with (
        staff_with_mfa(database_settings, clean_tables, clock, enrolled=False) as (
            app,
            _,
            _,
            _,
            _,
        ),
        fresh_client(app) as client,
    ):
        await register(client, "plain@example.com")
        grant_sql(clean_tables, "plain@example.com")
        done = await sign_in(client, "plain@example.com", GOOD_PASSWORD)
        assert done.json()["mfa_required"] is False
        assert (await client.get(f"{ADMIN}/audit")).status_code == 200
