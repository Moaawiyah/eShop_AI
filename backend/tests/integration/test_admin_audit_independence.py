"""Back-office writes and their audit entry do not depend on the security-audit queue
(FR-ADM-010): same transaction, so one cannot be committed without the other."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.api import security_audit
from app.core.settings import Settings
from app.database.engine import Database
from app.platform import audit
from app.platform.rate_limit import RateLimiter
from tests.integration.admin_support import signed_in
from tests.integration.audit_sweep_cases import CASES, Case, Env
from tests.integration.security_audit_support import write_rows

pytestmark = pytest.mark.anyio
STAFF = "staff@example.com"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


def business_state(engine: Engine) -> dict[str, list[str]]:
    with engine.connect() as conn:
        tables = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        return {
            name: sorted(str(row) for row in conn.execute(text(f'SELECT * FROM "{name}"')))  # noqa: S608
            for name in tables
            if name != "audit_events"
        }


def break_the_queue(monkeypatch: pytest.MonkeyPatch, broken: str) -> None:
    async def dead(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("unavailable")

    if broken == "full_queue":
        monkeypatch.setattr(security_audit, "QUEUE_LIMIT", 0)
    elif broken == "dead_writer":
        monkeypatch.setattr(security_audit.SecurityAuditQueue, "flush", dead)
        monkeypatch.setattr(security_audit, "write_entry", dead)
    else:  # the queue's flood budget in Redis; sessions and request limits keep working
        real = RateLimiter.hit_all

        async def hit_all(self: RateLimiter, rules: Any) -> Any:
            if any(rule.name.startswith("secaudit") for rule, _ in rules):
                raise ConnectionError("unavailable")
            return await real(self, rules)

        monkeypatch.setattr(RateLimiter, "hit_all", hit_all)


@pytest.mark.parametrize("broken", ["full_queue", "dead_writer", "redis_budget"])
@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.method} {case.path}")
async def test_a_write_keeps_its_entry_whatever_happens_to_the_queue(
    case: Case,
    broken: str,
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(database_settings)
    try:
        async with signed_in(database_settings, clean_tables, STAFF, role=case.role) as (
            _,
            client,
            user_id,
        ):
            env = Env(database_settings, clean_tables, client, user_id, database)
            write = await case.prepare(env)
            before = len(write_rows(clean_tables))
            with monkeypatch.context() as patch:
                break_the_queue(patch, broken)
                response = await client.request(write.method, write.url, **write.kwargs)
            assert 200 <= response.status_code < 300, response.text
            assert len(write_rows(clean_tables)) == before + 1
    finally:
        await database.dispose()


@pytest.mark.parametrize("case", CASES, ids=lambda case: f"{case.method} {case.path}")
async def test_a_write_whose_entry_fails_is_rolled_back(
    case: Case,
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("the audit insert failed")

    database = Database(database_settings)
    try:
        async with signed_in(database_settings, clean_tables, STAFF, role=case.role) as (
            _,
            client,
            user_id,
        ):
            env = Env(database_settings, clean_tables, client, user_id, database)
            write = await case.prepare(env)
            before = business_state(clean_tables)
            with monkeypatch.context() as patch:
                patch.setattr(audit, "record", failing)
                response = await client.request(write.method, write.url, **write.kwargs)
            assert response.status_code == 500, response.text
            assert business_state(clean_tables) == before
    finally:
        await database.dispose()
