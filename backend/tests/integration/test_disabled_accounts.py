"""A disabled account loses access at once and for good, whatever Redis does (NFR-SEC, SEC-02).

The account state and `users.credential_version` in PostgreSQL decide; the Redis sessions are
only a cache of who signed in. The tests stop the Redis cleanup before, during and after the
disabling and expect the same answer from every protected route.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from app.core.settings import Settings
from app.modules.admin import session_cleanup
from app.modules.auth.sessions import SessionStore
from app.modules.users import UsersService
from tests.conftest import LogCapture
from tests.integration.admin_support import ADMIN, count, signed_in, user_id_of
from tests.integration.auth_support import (
    API,
    CsrfClient,
    FakeClock,
    register,
    running_app,
    sign_in,
)
from tests.integration.conftest import RedisDown
from tests.integration.mfa_support import (
    MFA,
    code_for,
    fresh_client,
    staff_with_mfa,
    start_sign_in,
)
from tests.integration.order_admin_support import CUSTOMERS_URL, audit_entries

pytestmark = pytest.mark.anyio
ADA = "ada@example.com"
PROTECTED = ("/api/v1/orders", "/api/v1/me/addresses", "/api/v1/me/wishlist")


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def protected_codes(client: CsrfClient) -> set[int]:
    return {(await client.get(path)).status_code for path in PROTECTED}


async def is_signed_in(client: CsrfClient) -> bool:
    return bool((await client.get(f"{API}/session")).json()["authenticated"])


async def test_an_outage_during_disabling_does_not_keep_the_session_alive(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
    log_capture: LogCapture,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        assert await protected_codes(ada) == {200}
        monkeypatch.setattr(SessionStore, "revoke_user", redis_down)
        disabled = await admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable")
        # The change is committed and in force, so it is reported as done, not as a failure.
        assert (disabled.status_code, disabled.json()["is_active"]) == (200, False)
        assert len(audit_entries(clean_tables, "customer.disable")) == 1
        assert await protected_codes(ada) == {401}
        assert not await is_signed_in(ada)
    events = [r["event"] for r in log_capture.records]
    assert "sessions_revoke_deferred" in events
    assert "session_rejected_inactive_account" in events


async def test_an_outage_between_the_generation_and_the_deletion_changes_nothing(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        monkeypatch.setattr(SessionStore, "_delete_indexed", redis_down)
        assert (await admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable")).status_code == 200
        assert await protected_codes(ada) == {401}


async def test_an_outage_before_disabling_refuses_the_request_and_changes_nothing(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        admin.auto_csrf = False
        token = (await admin.get(f"{API}/csrf")).json()["csrf_token"]
        url, headers = f"{CUSTOMERS_URL}/{ada_id}/disable", {"X-CSRF-Token": token}
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "peek", redis_down)
            assert (await admin.post(url, headers=headers)).status_code == 503
            assert await protected_codes(ada) == {503}  # never 200 from an unreadable session
        assert audit_entries(clean_tables, "customer.disable") == []
        assert await protected_codes(ada) == {200}  # still active: the request did nothing
        assert (await admin.post(url, headers=headers)).status_code == 200
        assert await protected_codes(ada) == {401}


async def test_sessions_that_survived_the_outage_stay_dead_after_recovery_and_re_enabling(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (app, ada, ada_id),
        running_app(database_settings) as (_, phone),
    ):
        assert (await sign_in(phone, ADA)).status_code == 200
        sessions: SessionStore = app.state.auth.sessions
        held = set(await sessions.member_hashes(ada_id))
        assert len(held) >= 2
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            assert (await admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable")).status_code == 200
        # Redis is back and still holds both sessions: nothing deleted them.
        assert set(await sessions.member_hashes(ada_id)) == held
        assert await protected_codes(ada) == {401}
        assert (await admin.post(f"{CUSTOMERS_URL}/{ada_id}/enable")).status_code == 200
        assert await protected_codes(phone) == {401}  # unused since before the disabling
        assert not await is_signed_in(phone)
        assert (await sign_in(phone, ADA)).status_code == 200  # a new sign-in works
        assert await protected_codes(phone) == {200}


async def test_repeating_the_disabling_finishes_the_deferred_cleanup(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (app, _ada, ada_id),
    ):
        url = f"{CUSTOMERS_URL}/{ada_id}/disable"
        with monkeypatch.context() as outage:
            outage.setattr(SessionStore, "revoke_user", redis_down)
            assert (await admin.post(url)).status_code == 200
        assert (await admin.post(url)).status_code == 200
        assert await app.state.auth.sessions.member_hashes(ada_id) == []
    assert len(audit_entries(clean_tables, "customer.disable")) == 1
    assert count(clean_tables, "SELECT credential_version FROM users WHERE id = :i", i=ada_id) == 1


async def test_requests_racing_the_disabling_never_succeed_after_it_returned(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        monkeypatch.setattr(SessionStore, "revoke_user", redis_down)
        disabling = asyncio.create_task(admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable"))
        during: list[int] = []
        while not disabling.done():
            during += await protected_codes(ada)
        assert (await disabling).status_code == 200
        after = await asyncio.gather(*(ada.get(PROTECTED[0]) for _ in range(10)))
    assert set(during) <= {200, 401}
    assert {r.status_code for r in after} == {401}


async def test_a_sign_in_that_passed_the_password_check_first_gets_no_usable_session(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        running_app(database_settings) as (_, ada),
    ):
        await register(ada, ADA)
        ada_id = user_id_of(clean_tables, ADA)
        create = SessionStore.create

        async def disabled_meanwhile(self: SessionStore, **kwargs: object) -> object:
            if kwargs.get("user_id") == ada_id:
                url = f"{CUSTOMERS_URL}/{ada_id}/disable"
                assert (await admin.post(url)).status_code == 200
            return await create(self, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(SessionStore, "create", disabled_meanwhile)
        await sign_in(ada, ADA)
        monkeypatch.undo()
        assert await protected_codes(ada) == {401}


async def test_an_account_disabled_outside_the_application_is_refused_too(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id):
        with clean_tables.begin() as conn:  # no version change, no revocation at all
            conn.execute(text("UPDATE users SET is_active = false WHERE id = :i"), {"i": ada_id})
        assert await protected_codes(ada) == {401}


async def test_enabling_never_revives_a_session_of_an_account_disabled_the_old_way(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """Disabled by an older release or by SQL: no version change, the Redis record is left."""
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        with clean_tables.begin() as conn:
            conn.execute(text("UPDATE users SET is_active = false WHERE id = :i"), {"i": ada_id})
        assert (await admin.post(f"{CUSTOMERS_URL}/{ada_id}/enable")).status_code == 200
        assert await protected_codes(ada) == {401}


async def test_a_hanging_redis_does_not_keep_the_administrator_waiting(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def hangs(_self: SessionStore, _user_id: int) -> int:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        monkeypatch.setattr(session_cleanup, "SESSION_CLEANUP_SECONDS", 0.05)
        monkeypatch.setattr(SessionStore, "revoke_user", hangs)
        async with asyncio.timeout(5):
            response = await admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable")
        assert response.status_code == 200
        assert await protected_codes(ada) == {401}


async def test_access_is_refused_when_the_account_state_cannot_be_read(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(self: UsersService, user_id: int) -> int | None:
        raise OperationalError("SELECT", {}, Exception("the database is unreachable"))

    async with signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, _):
        monkeypatch.setattr(UsersService, "active_credential_version", unavailable)
        assert await protected_codes(ada) == {503}


async def test_a_disabled_back_office_user_loses_access_during_an_outage(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, "staff@example.com", role="order_manager") as (
            _,
            staff,
            staff_id,
        ),
    ):
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200
        monkeypatch.setattr(SessionStore, "revoke_user", redis_down)
        assert (await admin.post(f"{CUSTOMERS_URL}/{staff_id}/disable")).status_code == 200
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 401
        assert not await is_signed_in(staff)


async def test_revoking_a_role_still_ends_back_office_access_at_once(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with (
        signed_in(database_settings, clean_tables, "staff@example.com", role="order_manager") as (
            _,
            staff,
            staff_id,
        ),
    ):
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 200
        with clean_tables.begin() as conn:  # committed, the Redis revocation never ran
            conn.execute(text("DELETE FROM user_roles WHERE user_id = :i"), {"i": staff_id})
        assert (await staff.get(f"{ADMIN}/orders")).status_code == 403


@pytest.mark.parametrize("enabled_again", [False, True])
@pytest.mark.parametrize("outage", [False, True])
async def test_a_pending_second_factor_gives_no_access_after_a_disabling(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    redis_down: RedisDown,
    outage: bool,
    enabled_again: bool,
) -> None:
    clock = FakeClock()
    async with (
        staff_with_mfa(database_settings, clean_tables, clock) as (app, _, staff_id, secret, _),
        signed_in(database_settings, clean_tables, "other@example.com", clock=clock) as (
            _,
            other,
            _,
        ),
        fresh_client(app) as client,
    ):
        assert (await start_sign_in(client)).json()["mfa_required"] is True
        with monkeypatch.context() as patched:
            if outage:  # the session generation stays: only the credential version protects
                patched.setattr(SessionStore, "revoke_user", redis_down)
            assert (await other.post(f"{CUSTOMERS_URL}/{staff_id}/disable")).status_code == 200
        if enabled_again:
            assert (await other.post(f"{CUSTOMERS_URL}/{staff_id}/enable")).status_code == 200
        clock.advance(seconds=30)  # a code that was not used for the enrollment
        verified = await client.post(f"{MFA}/verify", json={"code": code_for(secret, clock)})
        if not enabled_again:
            assert (verified.status_code, verified.json()["code"]) == (401, "mfa_challenge_expired")
        assert not await is_signed_in(client)
        assert (await client.get(f"{ADMIN}/orders")).status_code == 401
