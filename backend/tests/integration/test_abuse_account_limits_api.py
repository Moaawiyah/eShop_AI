"""Password reset and MFA: a refused client charges nobody's account (ADR-0014)."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from tests.integration.auth_support import FakeClock, running_app
from tests.integration.mfa_support import (
    MFA,
    clear_redis,
    code_for,
    fresh_client,
    staff_with_mfa,
    start_sign_in,
)
from tests.integration.reset_support import REQUEST, reset_settings

pytestmark = pytest.mark.anyio
VERIFY = f"{MFA}/verify"
WRONG = {"code": "000000"}


@pytest.fixture(autouse=True)
async def _stores(
    clean_tables: Engine, live_redis: None, database_settings: Settings
) -> AsyncIterator[None]:
    await clear_redis(database_settings)
    yield
    # User IDs restart with the tables: leave no counter, lockout or session for the next test.
    await clear_redis(database_settings)


def email() -> str:
    return f"user-{secrets.token_hex(6)}@example.com"


async def test_refused_reset_requests_do_not_use_up_the_owners_quota(
    database_settings: Settings,
) -> None:
    settings = reset_settings(
        database_settings,
        rate_limit_password_reset_ip_per_hour=2,
        rate_limit_password_reset_account_per_hour=3,
    )
    victim = email()
    async with running_app(settings) as (_, attacker):
        for _ in range(2):
            assert (await attacker.post(REQUEST, json={"email": email()})).status_code == 202
        codes = [
            (await attacker.post(REQUEST, json={"email": victim})).status_code for _ in "12345"
        ]
    assert codes == [429] * 5
    async with running_app(settings) as (_, owner):
        codes = [(await owner.post(REQUEST, json={"email": victim})).status_code for _ in "12"]
        assert codes == [202, 202]
    async with running_app(settings) as (_, third):  # the account limit still triggers
        codes = [(await third.post(REQUEST, json={"email": victim})).status_code for _ in "12"]
        assert codes == [202, 429]


async def test_refused_mfa_attempts_do_not_lock_the_owner_out(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    settings = database_settings.model_copy(update={"rate_limit_signin_per_minute": 5})
    async with staff_with_mfa(settings, clean_tables, clock) as (app, _, _, secret, _):
        clock.advance(seconds=31)  # the enrollment code's step is already used
        async with fresh_client(app) as attacker:
            for _ in range(5):  # without a challenge: only the address is counted
                assert (await attacker.post(VERIFY, json=WRONG)).status_code == 401
            await start_sign_in(attacker)  # somebody who knows the password
            codes = [(await attacker.post(VERIFY, json=WRONG)).status_code for _ in range(8)]
        assert codes == [429] * 8
        async with fresh_client(app) as owner:
            await start_sign_in(owner)
            done = await owner.post(VERIFY, json={"code": code_for(secret, clock)})
            assert done.status_code == 200


async def test_the_mfa_limit_per_user_still_triggers_across_addresses(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    settings = database_settings.model_copy(update={"rate_limit_signin_per_minute": 5})
    async with staff_with_mfa(settings, clean_tables, clock) as (app, _, _, _, _):
        codes = []
        for _ in range(7):
            async with fresh_client(app) as client:
                await start_sign_in(client)
                codes.append((await client.post(VERIFY, json=WRONG)).status_code)
    assert codes == [401] * 5 + [429] * 2
