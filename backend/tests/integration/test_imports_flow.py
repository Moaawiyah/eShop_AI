"""End-to-end product import: dry run, confirm, worker, idempotency (AC-021, AC-022, AC-025)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import signed_in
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
    work,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def test_dry_run_reports_and_writes_nothing_then_confirm_imports(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    rows = [row(1), row(2), row(3, price_cents="12.50"), row(4, gtin="4006381333932")]
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        response = await upload(client, csv_text(rows))
        assert response.status_code == 201, response.text
        report = response.json()
        assert report["summary"]["total_rows"] == 4
        assert report["summary"]["would_create"] == 2
        assert report["summary"]["invalid_rows"] == 2
        assert {(i["row"], i["field"]) for i in report["issues"]} == {
            (4, "price_cents"),
            (5, "gtin"),
        }
        assert product_count(clean_tables) == 0  # AC-021: nothing written
        assert scalar(clean_tables, "SELECT count(*) FROM import_jobs") == 0

        accepted = await confirm(client, report["upload_id"])
        assert accepted.status_code == 202, accepted.text
        assert await work(database_settings) == 1
        detail = (await client.get(f"{IMPORTS}/{accepted.json()['id']}")).json()
    await database.dispose()
    assert detail["status"] == "partially_succeeded"
    assert detail["counts"] == {"created": 2, "updated": 0, "skipped": 0, "failed": 2}
    assert product_count(clean_tables) == 2
    assert scalar(clean_tables, "SELECT count(*) FROM import_job_errors") == 2
    assert scalar(clean_tables, "SELECT count(*) FROM inventory_items") == 2


async def test_importing_the_same_file_twice_creates_no_duplicates(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    content = csv_text([row(n) for n in range(1, 6)])
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        for _ in range(2):
            report = (await upload(client, content)).json()
            assert (await confirm(client, report["upload_id"])).status_code == 202
            await work(database_settings)
        jobs = (await client.get(IMPORTS)).json()["items"]
    await database.dispose()
    assert product_count(clean_tables) == 5  # AC-022
    first, second = sorted(jobs, key=lambda j: j["id"])
    assert first["counts"]["created"] == 5
    assert second["counts"] == {"created": 0, "updated": 0, "skipped": 5, "failed": 0}
    assert second["status"] == "succeeded"
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 0


async def test_a_price_change_records_exactly_one_history_row(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        for price in (50_000, 45_000, 45_000):
            report = (await upload(client, csv_text([row(1, price_cents=price)]))).json()
            await confirm(client, report["upload_id"])
            await work(database_settings)
    await database.dispose()
    assert scalar(clean_tables, "SELECT count(*) FROM price_history") == 1  # AC-025
    history = fetch(
        clean_tables,
        "SELECT old_price_cents, new_price_cents, source, simulated FROM price_history",
    )
    assert history == [(50_000, 45_000, "file-import", False)]
    assert scalar(clean_tables, "SELECT price_cents FROM products") == 45_000
