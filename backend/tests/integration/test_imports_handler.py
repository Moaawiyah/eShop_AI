"""The `import_products` handler: batch transactions, retries, final failure (SHOP-055)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.errors import InvalidResponse
from app.integrations.product_data.models import ParsedFile
from app.modules.catalog import CatalogImportWriter
from tests.integration.admin_support import signed_in
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    csv_text,
    fetch,
    make_catalog,
    product_count,
    row,
    upload,
    work,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


class BrokenParser:
    name = "broken"

    def parse_file(self, filename: str, content: bytes) -> ParsedFile:
        raise InvalidResponse("CSV is malformed", provider="x", operation="parse_file")


def fail_second_batch(monkeypatch: pytest.MonkeyPatch, times: int = 1) -> None:
    """Make the writer's second `apply` call of each run raise, `times` times in total."""
    real = CatalogImportWriter.apply
    state = {"calls": 0, "raised": 0}

    async def flaky(self: CatalogImportWriter, rows: Any, now: Any) -> Any:
        state["calls"] += 1
        if state["calls"] >= 2 and state["raised"] < times:
            state["raised"] += 1
            raise RuntimeError("simulated database failure")
        return await real(self, rows, now)

    monkeypatch.setattr(CatalogImportWriter, "apply", flaky)


async def staged(client: Any, rows: int) -> int:
    report = (await upload(client, csv_text([row(n) for n in range(1, rows + 1)]))).json()
    return int((await confirm(client, report["upload_id"])).json()["id"])


async def test_batches_commit_separately_and_a_retry_finishes_without_duplicates(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    fail_second_batch(monkeypatch)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        import_id = await staged(client, 5)
        await work(database_settings, handler_batch=2, limit=1)  # batch 1 commits, batch 2 raises
        assert product_count(clean_tables) == 2
        assert (await client.get(f"{IMPORTS}/{import_id}")).json()["status"] == "queued"
        await work(database_settings, handler_batch=2, wait=1.0)  # the retry runs the whole file
        detail = (await client.get(f"{IMPORTS}/{import_id}")).json()
    await database.dispose()
    assert product_count(clean_tables) == 5
    assert detail["status"] == "succeeded"
    assert detail["counts"] == {"created": 3, "updated": 0, "skipped": 2, "failed": 0}
    assert [a["outcome"] for a in detail["attempts"]] == ["transient_error", "succeeded"]


async def test_the_final_failed_attempt_marks_the_import_failed(
    database_settings: Settings, clean_tables: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    fail_second_batch(monkeypatch, times=10)
    two_attempts = database_settings.model_copy(update={"job_max_attempts": 2})  # as POLICY
    async with signed_in(two_attempts, clean_tables) as (_, client, _user):
        import_id = await staged(client, 4)
        await work(database_settings, handler_batch=2, wait=1.0)
        detail = (await client.get(f"{IMPORTS}/{import_id}")).json()
        listed = (await client.get(f"{IMPORTS}?status=failed")).json()
    await database.dispose()
    assert detail["status"] == "failed"
    assert detail["can_retry"] is True
    assert [i["id"] for i in listed["items"]] == [import_id]
    assert "simulated database failure" in detail["last_error"]
    assert fetch(clean_tables, "SELECT status FROM import_jobs") == [("failed",)]


async def test_an_unparsable_stored_file_fails_the_import_permanently(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        import_id = await staged(client, 1)
        await work(database_settings, parser=BrokenParser())
        detail = (await client.get(f"{IMPORTS}/{import_id}")).json()
        errors = (await client.get(f"{IMPORTS}/{import_id}/errors")).json()["items"]
    await database.dispose()
    assert (detail["status"], detail["counts"]["failed"]) == ("failed", 1)
    assert [(e["row"], e["reason"]) for e in errors] == [(0, "CSV is malformed")]
    assert len(detail["attempts"]) == 1  # permanent: no retries
    assert product_count(clean_tables) == 0


async def test_a_payload_without_a_file_id_is_a_permanent_failure(
    database_settings: Settings, clean_tables: Engine
) -> None:
    from app.platform.jobs import JobQueue  # local: only this test enqueues by hand

    database = Database(database_settings)
    async with database.session() as session:
        await JobQueue().enqueue(session, "import_products", {"oops": 1})
        await session.commit()
    assert await work(database_settings) == 1
    await database.dispose()
    assert fetch(clean_tables, "SELECT status, dead_lettered_at IS NOT NULL FROM jobs") == [
        ("failed", True)
    ]
