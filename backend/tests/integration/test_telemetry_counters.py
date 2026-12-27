"""Every counter counts what happened, once, and only after it was saved (SHOP-088)."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta

import httpx2 as httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import Settings
from app.core.telemetry import catalog, metrics
from app.database.engine import Database
from app.database.redis import RedisStore
from app.platform.gatekeeper import TokenLimits
from app.platform.gatekeeper.budget import TokenScope
from app.platform.gatekeeper.fallback import FallbackKind
from app.platform.jobs import JobContext, JobResult, PermanentJobError
from app.platform.telemetry import PrometheusMetrics
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import running_app, sign_in
from tests.integration.commerce_support import customer_client, paid_order, seed_products
from tests.integration.gatekeeper_support import make_gatekeeper, make_policy, unique_provider
from tests.integration.imports_support import (
    confirm,
    csv_text,
    make_catalog,
    row,
    upload,
    work,
)
from tests.integration.jobs_support import POLICY, FakeClock, Harness
from tests.telemetry_support import recorded_metrics, value

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("live_redis")]


@pytest.fixture
async def harness(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Harness]:
    database = Database(database_settings)
    try:
        yield Harness(database, FakeClock())
    finally:
        await database.dispose()


@pytest.fixture
def recorded() -> Iterator[PrometheusMetrics]:
    with recorded_metrics(job_type={"demo", "import_products"}) as adapter:
        yield adapter


def jobs(recorded: PrometheusMetrics, outcome: str) -> float:
    return value(recorded, catalog.JOBS_FINISHED, job_type="demo", outcome=outcome)


async def test_outcomes_of_job_executions(harness: Harness, recorded: PrometheusMetrics) -> None:
    async def handler(context: JobContext) -> JobResult:
        match context.payload["do"]:
            case "fail":
                raise PermanentJobError("no")
            case "retry":
                raise RuntimeError("later")
            case "partial":
                return JobResult(partial=True)
        return JobResult()

    harness.handle("demo", handler)
    for action in ("work", "partial", "fail", "retry"):
        await harness.enqueue(payload={"do": action})
        assert await harness.worker().run_once()
    for outcome in ("succeeded", "partially_succeeded", "failed", "retried"):
        assert jobs(recorded, outcome) == 1, outcome
    assert value(recorded, catalog.JOB_DURATION, "_count", job_type="demo") == 4


async def test_jobs_of_dead_workers_are_counted_when_they_are_taken_back(
    harness: Harness, recorded: PrometheusMetrics
) -> None:
    await harness.enqueue()
    for _ in range(POLICY.max_attempts):
        harness.clock.advance(seconds=200)
        assert await harness.repository.claim("dies", timedelta(seconds=30)) is not None
        harness.clock.advance(seconds=31)
        await harness.repository.claim("sweeper", timedelta(seconds=30))
    assert jobs(recorded, "retried") == POLICY.max_attempts - 1
    assert jobs(recorded, "failed") == 1


async def test_a_job_given_back_and_one_the_database_did_not_take(
    harness: Harness, recorded: PrometheusMetrics, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def handler(_: JobContext) -> None:
        if not started.is_set():
            started.set()
            await asyncio.sleep(30)

    harness.handle("demo", handler)
    await harness.enqueue()
    task = asyncio.create_task(harness.worker().run_once())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert jobs(recorded, "released") == 1

    async def lost(*_: object, **__: object) -> bool:
        raise ConnectionError

    monkeypatch.setattr(harness.repository, "succeed", lost)
    harness.clock.advance(seconds=1)
    with pytest.raises(ConnectionError):
        await harness.worker().run_once()  # the same job again
    assert jobs(recorded, "unrecorded") == 1


async def test_imports_and_their_rows(
    database_settings: Settings, clean_tables: Engine, recorded: PrometheusMetrics
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    await database.dispose()
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        rows = [row(number) for number in range(1, 121)] + [row(121, gtin="4006381333932")]
        for content in (csv_text(rows), csv_text([row(500, gtin="4006381333932")])):
            metrics.use(recorded)  # building the application switched them off
            report = (await upload(client, content)).json()
            assert (await confirm(client, report["upload_id"])).status_code == 202
            await work(database_settings)
    outcomes = {
        outcome: value(recorded, catalog.IMPORTS_FINISHED, outcome=outcome)
        for outcome in ("succeeded", "partially_succeeded", "failed")
    }
    assert outcomes == {"succeeded": 0, "partially_succeeded": 1, "failed": 1}
    assert value(recorded, catalog.IMPORT_ROWS, result="created") == 120
    assert value(recorded, catalog.IMPORT_ROWS, result="failed") == 2
    assert value(recorded, catalog.IMPORT_RATE, "_count") == 1  # not for the file with one row


async def test_an_import_that_fails_for_good_is_counted_once(
    database_settings: Settings,
    clean_tables: Engine,
    recorded: PrometheusMetrics,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two attempts end in an unexpected error; only the last one ends the import."""

    async def broken(*_: object, **__: object) -> None:
        raise ConnectionError

    database = Database(database_settings)
    await make_catalog(database)
    await database.dispose()
    two = database_settings.model_copy(update={"job_max_attempts": 2})
    async with signed_in(two, clean_tables) as (_, client, _user):
        metrics.use(recorded)
        report = (await upload(client, csv_text([row(1)]))).json()
        assert (await confirm(client, report["upload_id"])).status_code == 202
        monkeypatch.setattr("app.modules.imports.handler.CatalogImportWriter.apply", broken)
        assert await work(database_settings, limit=1) == 1
        assert value(recorded, catalog.IMPORTS_FINISHED, outcome="failed") == 0
        with clean_tables.begin() as connection:
            connection.execute(text("UPDATE jobs SET run_at = now()"))  # no waiting
        assert await work(database_settings, limit=1) == 1
    assert value(recorded, catalog.IMPORTS_FINISHED, outcome="failed") == 1


async def test_a_declined_payment_is_not_a_paid_checkout(
    database_settings: Settings, clean_tables: Engine, recorded: PrometheusMetrics
) -> None:
    database = Database(database_settings)
    async with database.session() as session:
        seed = await seed_products(session)
    await database.dispose()
    async with customer_client(database_settings) as (_, client):
        metrics.use(recorded)
        await paid_order(client, seed.cheap, payment_outcome="declined")
    assert value(recorded, catalog.CHECKOUTS, outcome="payment_failed") == 1
    assert value(recorded, catalog.CHECKOUTS, outcome="paid") == 0
    assert value(recorded, catalog.PAYMENTS, outcome="declined") == 1
    assert value(recorded, catalog.PAYMENTS, outcome="approved") == 0


async def test_an_adjustment_that_is_not_saved_is_not_counted(
    database_settings: Settings,
    clean_tables: Engine,
    recorded: PrometheusMetrics,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(database_settings)
    async with database.session() as session:
        seed = await seed_products(session)
    await database.dispose()

    async def lost(_: AsyncSession) -> None:
        raise ConnectionError

    path = f"/api/v1/admin/inventory/{seed.cheap}/adjustments"
    async with signed_in(database_settings, clean_tables) as (app, client, _user):
        client._transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        token = (await client.get("/api/v1/auth/csrf")).json()["csrf_token"]
        metrics.use(recorded)
        monkeypatch.setattr(AsyncSession, "commit", lost)
        body = {"delta": 5, "reason": "received"}
        response = await client.post(path, json=body, headers={"X-CSRF-Token": token})
        assert response.status_code == 500, response.text
    assert value(recorded, catalog.INVENTORY_ADJUSTMENTS, reason="received") == 0


async def test_saved_inventory_adjustments(
    database_settings: Settings, clean_tables: Engine, recorded: PrometheusMetrics
) -> None:
    database = Database(database_settings)
    async with database.session() as session:
        seed = await seed_products(session)
    await database.dispose()
    path = f"/api/v1/admin/inventory/{seed.cheap}/adjustments"
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        metrics.use(recorded)
        assert (await client.post(path, json={"delta": 5, "reason": "received"})).is_success
        refused = await client.post(path, json={"delta": -999, "reason": "lost"})
        assert refused.status_code == 409
    assert value(recorded, catalog.INVENTORY_ADJUSTMENTS, reason="received") == 1
    assert value(recorded, catalog.INVENTORY_ADJUSTMENTS, reason="lost") == 0


async def test_rate_limits_by_rule(
    database_settings: Settings, migrated: Engine, recorded: PrometheusMetrics
) -> None:
    strict = database_settings.model_copy(update={"rate_limit_signin_per_minute": 1})
    async with running_app(strict) as (app, client):
        scope = app.state.rate_rules.signin_ip.scope
        with recorded_metrics(rule=app.state.rate_rules.scopes()) as own:
            email = f"{secrets.token_hex(8)}@example.com"  # the account has a counter of its own
            codes = [(await sign_in(client, email)).status_code for _ in range(3)]
            assert codes == [401, 429, 429]
            assert value(own, catalog.RATE_LIMITED, rule=scope) == 2


async def test_gatekeeper_decisions_and_budgets(database_settings: Settings) -> None:
    redis = RedisStore(database_settings)
    name = unique_provider()
    limits = TokenLimits(100, 300, 150, FallbackKind.DEGRADED_MESSAGE, 1000, 100_000)
    gatekeeper = make_gatekeeper(
        redis, {name: make_policy(requests_per_minute=1)}, tokens=limits, external_llm=True
    )
    try:
        with recorded_metrics(provider={name}) as recorded:
            for _ in range(2):
                await gatekeeper.check(name, "generate")
            for _ in range(2):
                await gatekeeper.reserve_tokens(TokenScope(name, "session"), 100, cents=1)
            await gatekeeper.check("someone@example.com", "generate")

            def checks(check: str, result: str, provider: str = name) -> float:
                labels = {"provider": provider, "check": check, "result": result}
                return value(recorded, catalog.GATEKEEPER_CHECKS, **labels)

            assert checks("request", "allowed") == 1
            assert checks("request", "quota_minute_exhausted") == 1
            assert checks("tokens", "allowed") == 1
            assert checks("tokens", "token_budget_day") == 1
            assert checks("request", "provider_unknown", "other") == 1
            assert "example.com" not in recorded.exposition().decode()
        use = await gatekeeper.budget_use(name)
        assert (use.tokens, use.tokens_limit) == (100, 150)
        assert use.cents >= 1
    finally:
        await redis.close()
