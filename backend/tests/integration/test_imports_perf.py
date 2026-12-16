"""Import throughput (AC-026, NFR-PERF-009): 10,000 valid records at 1,000 records per minute or
better. The rate is measured on the job itself (parse, validate, upsert, commit), from its start
to its finish, against the local PostgreSQL of the test run; PE-1 is the reference environment
for the official figure (SHOP-081)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import signed_in
from tests.integration.imports_support import (
    confirm,
    csv_text,
    make_catalog,
    product_count,
    row,
    scalar,
    upload,
    work,
)

pytestmark = pytest.mark.anyio
RECORDS = 10_000
MINIMUM_PER_MINUTE = 1_000


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


async def test_ten_thousand_valid_records_import_at_the_required_rate(
    database_settings: Settings, clean_tables: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    content = csv_text([row(n, mpn=f"MPN-{n}") for n in range(1, RECORDS + 1)])
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        report = (await upload(client, content)).json()
        assert report["summary"]["would_create"] == RECORDS
        await confirm(client, report["upload_id"])
        assert await work(database_settings) == 1
    await database.dispose()
    seconds = float(
        scalar(
            clean_tables,
            "SELECT extract(epoch FROM finished_at - started_at) FROM import_jobs",
        )
    )
    rate = RECORDS / seconds * 60
    with capsys.disabled():
        print(f"\nAC-026: {RECORDS} records in {seconds:.1f}s = {rate:,.0f} records/minute")  # noqa: T201
    assert product_count(clean_tables) == RECORDS
    assert scalar(clean_tables, "SELECT status FROM import_jobs") == "succeeded"
    assert rate >= MINIMUM_PER_MINUTE
