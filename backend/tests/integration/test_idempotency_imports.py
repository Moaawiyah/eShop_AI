"""`import_products` under crashes, lease expiry, retries and takeovers (SHOP-052).

Guarantee: whatever the interleaving, every file row yields one product, one zero-stock row and at
most one `price_history` row per price change; a stale execution (lease reclaimed) cannot commit a
batch; a finished import is never recomputed. Residual: after a crash MID-run the re-run starts its
counts again, so rows the crashed attempt wrote count as skipped instead of created.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.product_data.mock import MockProductData
from app.modules.catalog import CatalogImportWriter
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS, ImportRun, import_products_handler
from app.platform.jobs import JobRegistry, JobStatus
from tests.integration.admin_support import signed_in
from tests.integration.idempotency_support import (
    ProcessCrash,
    context_of,
    crash_after,
    expire_and_reclaim,
    take_over,
)
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    fetch,
    make_catalog,
    product_count,
    row,
    scalar,
    upload,
)
from tests.integration.jobs_support import FakeClock, Harness

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    await make_catalog(database)
    try:
        yield database
    finally:
        await database.dispose()


def rig(database: Database) -> tuple[Harness, Any]:
    harness = Harness(
        database, FakeClock(datetime.now(UTC) + timedelta(minutes=5))
    )  # API jobs: real clock
    handler = import_products_handler(
        database.sessions, MockProductData(), batch_size=2, image_hosts=()
    )
    harness.handle(JOB_IMPORT_PRODUCTS, handler)
    return harness, handler


async def stage(client: Any, rows: int, **over: Any) -> int:
    body = csv_text([row(n, **over(n) if callable(over) else over) for n in range(1, rows + 1)])
    report = (await upload(client, body)).json()
    return int((await confirm(client, report["upload_id"])).json()["id"])


def crash_on_second_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    real = CatalogImportWriter.apply
    calls = {"n": 0}

    async def dying(self: CatalogImportWriter, rows: Any, now: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ProcessCrash
        return await real(self, rows, now)

    monkeypatch.setattr(CatalogImportWriter, "apply", dying)


def stock_rows(engine: Engine) -> int:
    return int(scalar(engine, "SELECT count(*) FROM inventory_items"))


async def test_a_crash_between_batches_resumes_without_duplicates(
    database: Database,
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness, _ = rig(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        import_id = await stage(client, 5)
        with monkeypatch.context() as patch:
            crash_on_second_batch(patch)
            with pytest.raises(ProcessCrash):  # (a) batch 1 committed, batch 2 never did
                await harness.worker("w1").run_once()
        assert product_count(clean_tables) == 2
        await expire_and_reclaim(harness)
        assert await harness.worker("w2").run_once() is True
        detail = (await client.get(f"{IMPORTS}/{import_id}")).json()
    assert product_count(clean_tables) == 5
    assert scalar(clean_tables, "SELECT count(DISTINCT external_id) FROM products") == 5
    assert stock_rows(clean_tables) == 5
    assert detail["status"] == "succeeded"
    # documented residual: the two rows the crashed attempt wrote count as skipped on the re-run
    assert detail["counts"] == {"created": 3, "updated": 0, "skipped": 2, "failed": 0}
    assert [a["outcome"] for a in detail["attempts"]] == ["lease_expired", "succeeded"]


async def test_a_crash_between_batches_of_a_price_update_writes_one_history_row_per_product(
    database: Database,
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness, _ = rig(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await stage(client, 4)
        assert await harness.worker("w1").run_once() is True
        await stage(client, 4, price_cents=250_000)
        with monkeypatch.context() as patch:
            crash_on_second_batch(patch)
            with pytest.raises(ProcessCrash):
                await harness.worker("w1").run_once()
        assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 2
        await expire_and_reclaim(harness)
        assert await harness.worker("w2").run_once() is True
    pairs = fetch(clean_tables, "SELECT product_id, new_price_cents FROM price_history")
    assert len(pairs) == 4
    assert len({product_id for product_id, _ in pairs}) == 4
    assert {cents for _, cents in pairs} == {250_000}
    assert product_count(clean_tables) == 4


async def test_a_crash_after_the_final_commit_keeps_the_recorded_outcome(
    database: Database, database_settings: Settings, clean_tables: Engine
) -> None:
    harness, handler = rig(database)
    harness.registry = JobRegistry()
    harness.handle(JOB_IMPORT_PRODUCTS, crash_after(handler))  # (b)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        import_id = await stage(client, 5)
        with pytest.raises(ProcessCrash):
            await harness.worker("w1").run_once()
        sql = "SELECT status, created_count, skipped_count FROM import_jobs"
        assert fetch(clean_tables, sql) == [("succeeded", 5, 0)]  # committed before the crash
        await expire_and_reclaim(harness)
        harness.registry = JobRegistry()
        harness.handle(JOB_IMPORT_PRODUCTS, handler)
        assert await harness.worker("w2").run_once() is True
        after = (await client.get(f"{IMPORTS}/{import_id}")).json()
        queue_job = await harness.detail(1)
    assert after["counts"] == {
        "created": 5,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
    }  # the re-execution did not recompute the counts as "skipped"
    assert after["status"] == "succeeded"
    assert product_count(clean_tables) == 5
    assert queue_job.job.status == JobStatus.SUCCEEDED
    assert queue_job.job.result is not None
    assert queue_job.job.result["created"] == 5


async def test_a_stale_execution_cannot_write_another_batch_after_the_takeover(
    database: Database,
    database_settings: Settings,
    clean_tables: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness, handler = rig(database)
    taken: dict[str, Any] = {}
    real_write = ImportRun._write
    calls = {"n": 0}

    async def write_after_takeover(self: ImportRun, *args: Any, **kwargs: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # between batch 1 and batch 2 the lease expires and is taken over
            taken["job"] = await take_over(harness, "new")
        await real_write(self, *args, **kwargs)

    monkeypatch.setattr(ImportRun, "_write", write_after_takeover)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        import_id = await stage(client, 5)
        assert await harness.worker("old").run_once() is True  # lease lost: records nothing
        assert product_count(clean_tables) == 2  # batch 2 and 3 were never committed
        status = (await client.get(f"{IMPORTS}/{import_id}")).json()["status"]
        assert status == "running"  # the stale execution did not release or fail the import
        monkeypatch.undo()
        result = await handler(context_of(taken["job"], "new"))  # the new execution finishes
        assert await harness.repository.succeed(
            taken["job"].id, "new", partial=False, summary=result.summary, attempt=2
        )
        detail = (await client.get(f"{IMPORTS}/{import_id}")).json()
    assert product_count(clean_tables) == 5
    assert stock_rows(clean_tables) == 5
    counts = detail["counts"]
    assert sum(counts.values()) == 5  # nothing counted twice
    assert detail["status"] == "succeeded"
