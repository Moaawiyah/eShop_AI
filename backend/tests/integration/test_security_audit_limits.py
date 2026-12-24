"""The security audit write is bounded, separate from the request and harmless when it fails."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy import Engine

from app.api import security_audit
from app.core.security_events import security_event
from app.core.settings import Settings
from app.platform import audit
from tests.integration.admin_support import ADMIN, signed_in
from tests.integration.auth_support import API, FakeClock, running_app
from tests.integration.mfa_support import MFA, code_for, fresh_client, staff_with_mfa, start_sign_in
from tests.integration.security_audit_support import clear_audit_budgets, security_rows

pytestmark = pytest.mark.anyio
ADA = "ada@example.com"
DENIED = f"{ADMIN}/customers"


@pytest.fixture(autouse=True)
async def _stores(live_redis: None, database_settings: Settings) -> None:
    await clear_audit_budgets(database_settings)


async def test_failed_mfa_and_reauthentication_are_recorded(
    database_settings: Settings, clean_tables: Engine
) -> None:
    clock = FakeClock()
    async with staff_with_mfa(database_settings, clean_tables, clock) as (app, client, uid, s, _):
        wrong = "000000" if code_for(s, clock) != "000000" else "111111"
        async with fresh_client(app) as other:
            assert (await start_sign_in(other)).status_code == 200
            assert (await other.post(f"{MFA}/verify", json={"code": wrong})).status_code == 401
        body = {"password": "not the password at all"}
        assert (await client.post(f"{API}/reauthenticate", json=body)).status_code == 400
    mfa, reauth = security_rows(clean_tables)[-2:]
    assert (mfa["action"], mfa["actor_id"], mfa["target_id"]) == ("auth.mfa_failed", None, str(uid))
    assert (reauth["action"], reauth["actor_id"]) == ("auth.reauthentication_failed", uid)
    assert reauth["changes"] == {"method": {"after": "password"}}
    assert wrong not in str(mfa)
    assert "not the password" not in str(reauth)


async def test_the_total_budget_bounds_a_flood_from_many_networks(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(security_audit, "TOTAL_LIMIT", 3)
    for index in range(5):  # every client has its own address
        async with signed_in(
            database_settings, clean_tables, f"c{index}@example.com", role=None
        ) as (_, client, _):
            assert (await client.get(DENIED)).status_code == 403
    assert len(security_rows(clean_tables, "access.denied")) == 3


@pytest.mark.parametrize("fault", ["insert_fails", "redis_fails", "insert_hangs"])
async def test_a_failed_write_keeps_the_refusal(
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    async def fails(*_args: Any, **_kwargs: Any) -> None:
        raise ConnectionError("down")

    async def hangs(*_args: Any, **_kwargs: Any) -> None:
        await asyncio.sleep(3600)

    async with signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _):
        if fault == "redis_fails":
            monkeypatch.setattr(app.state.rate_limiter, "hit_all", fails)
        else:
            monkeypatch.setattr(audit, "record", hangs if fault == "insert_hangs" else fails)
            monkeypatch.setattr(security_audit, "WRITE_TIMEOUT_SECONDS", 0.2)
        response = await client.get(DENIED)
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied")
    assert security_rows(clean_tables) == []


async def test_the_request_and_its_entry_share_one_pooled_connection(
    database_settings: Settings, clean_tables: Engine
) -> None:
    """With a pool of one, a write holding a second connection could not happen."""
    single = database_settings.model_copy(
        update={"database_pool_size": 1, "database_max_overflow": 0}
    )
    async with signed_in(single, clean_tables) as (_, admin, admin_id):
        url = f"{ADMIN}/users/{admin_id}/roles/administrator"
        assert (await admin.delete(url)).status_code == 409
    assert [r["action"] for r in security_rows(clean_tables)] == ["role.change_refused"]


async def test_the_response_is_sent_before_the_entry_is_written(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    real = audit.record

    async def recording(*args: Any, **kwargs: Any) -> Any:
        order.append("written")
        return await real(*args, **kwargs)

    async with signed_in(database_settings, clean_tables, ADA, role=None) as (app, client, _):
        monkeypatch.setattr(audit, "record", recording)
        cookie = f"eshop_session={client.cookies['eshop_session']}".encode()

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.body" and not message.get("more_body"):
                order.append("sent")

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": DENIED,
            "raw_path": DENIED.encode(),
            "root_path": "",
            "query_string": b"",
            "headers": [(b"host", b"test"), (b"cookie", cookie)],
            "client": ("192.0.2.9", 1),
            "server": ("test", 80),
        }
        await app(scope, receive, send)
    assert order == ["sent", "written"]


async def test_a_denied_ai_tool_call_is_recorded(
    database_settings: Settings, clean_tables: Engine
) -> None:
    async with running_app(database_settings) as (app, client):

        @app.get("/probe-ai")
        async def probe() -> None:
            security_event("ai_tool_denied", assistant="shopper", tool="search", reason="scope")

        assert (await client.get("/probe-ai")).status_code == 200
    (row,) = security_rows(clean_tables)
    assert (row["action"], row["target_type"], row["target_id"]) == (
        "ai.tool_denied",
        "tool",
        "search",
    )


async def test_missing_mfa_enrollment_and_a_locked_second_factor_are_recorded(
    database_settings: Settings, clean_tables: Engine
) -> None:
    required = database_settings.model_copy(update={"admin_mfa_required": True})
    async with signed_in(required, clean_tables) as (_, admin, admin_id):
        assert (await admin.get(DENIED)).status_code == 403
    (denied,) = security_rows(clean_tables, "access.denied")
    assert (denied["actor_id"], denied["target_id"]) == (admin_id, DENIED)

    clock = FakeClock()
    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 2})
    await clear_audit_budgets(database_settings)
    async with staff_with_mfa(strict, clean_tables, clock) as (app, _, uid, secret, _):
        wrong = "000000" if code_for(secret, clock) != "000000" else "111111"
        async with fresh_client(app) as other:
            assert (await start_sign_in(other)).status_code == 200
            statuses = [
                (await other.post(f"{MFA}/verify", json={"code": wrong})).status_code
                for _ in range(3)
            ]
        assert statuses == [401, 401, 429]
    (locked,) = security_rows(clean_tables, "auth.sign_in_locked")
    assert (locked["target_id"], locked["changes"]) == (str(uid), {"step": {"after": "mfa"}})
