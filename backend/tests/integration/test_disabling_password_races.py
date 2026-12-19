"""An account disabled while its password is being changed stays disabled for good (SEC-02).

The password change verifies the account, hashes for a while and then writes. A disabling may
commit in between or right after the write; neither may leave a session that works again once
the account is enabled.
"""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.modules.users import UsersService
from tests.integration.admin_support import count, signed_in
from tests.integration.auth_support import API, GOOD_PASSWORD, FakeClock, register, running_app
from tests.integration.order_admin_support import CUSTOMERS_URL
from tests.integration.reset_support import CONFIRM, NEW_PASSWORD, reset_settings
from tests.integration.test_password_reset_api import issue_token

pytestmark = pytest.mark.anyio
ADA = "ada@example.com"
DISABLE = text(
    "UPDATE users SET is_active = false, credential_version = credential_version + 1"
    " WHERE lower(email) = :email"
)


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def password_hash(engine: Engine) -> str:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT password_hash FROM users WHERE lower(email) = :email"), {"email": ADA}
        )
        return str(found.scalar_one())


@pytest.mark.parametrize("moment", ["before the write", "after the write"])
async def test_a_password_change_racing_a_disabling_leaves_no_session(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    moment: str,
) -> None:
    async with (
        signed_in(database_settings, clean_tables) as (_, admin, _),
        signed_in(database_settings, clean_tables, ADA, role=None) as (_, ada, ada_id),
    ):
        real, before = UsersService.update_password_hash, password_hash(clean_tables)

        async def disable() -> None:
            response = await admin.post(f"{CUSTOMERS_URL}/{ada_id}/disable")
            assert response.status_code == 200

        async def racing(
            self: UsersService, user_id: int, new_hash: str, **checks: int
        ) -> int | None:
            if moment == "before the write":
                await disable()
            version = await real(self, user_id, new_hash, **checks)
            if moment == "after the write":
                await disable()
            return version

        with monkeypatch.context() as patched:
            patched.setattr(UsersService, "update_password_hash", racing)
            body = {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD}
            changed = await ada.post(f"{API}/password", json=body)
        if moment == "before the write":
            assert changed.status_code == 401
            assert password_hash(clean_tables) == before  # a disabled account keeps its password
        # Enable before the left-over session is used once: the worst case.
        assert (await admin.post(f"{CUSTOMERS_URL}/{ada_id}/enable")).status_code == 200
        assert (await ada.get("/api/v1/orders")).status_code == 401


async def test_a_password_reset_racing_a_disabling_changes_nothing(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, clock = reset_settings(database_settings), FakeClock()
    async with running_app(settings, clock) as (app, client):
        await register(client)
        token = await issue_token(settings, client, app, clock)
        real, before = UsersService.update_password_hash, password_hash(clean_tables)
        jobs = count(clean_tables, "SELECT count(*) FROM jobs")

        async def racing(
            self: UsersService, user_id: int, new_hash: str, **checks: int
        ) -> int | None:
            with clean_tables.begin() as conn:
                conn.execute(DISABLE, {"email": ADA})
            return await real(self, user_id, new_hash, **checks)

        monkeypatch.setattr(UsersService, "update_password_hash", racing)
        body = {"token": token, "new_password": NEW_PASSWORD}
        assert (await client.post(CONFIRM, json=body)).status_code == 400
        assert password_hash(clean_tables) == before
        # Rolled back with it: the token, the notice and the revocation job.
        assert count(clean_tables, "SELECT count(used_at) FROM password_reset_tokens") == 0
        assert count(clean_tables, "SELECT count(*) FROM jobs") == jobs
