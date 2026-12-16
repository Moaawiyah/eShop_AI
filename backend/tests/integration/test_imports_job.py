"""Import job behaviour: duplicates, updates, conflicts, retry links, JSON (SHOP-055)."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

import pytest
from sqlalchemy import Engine, select

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog.models import Brand, Category
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import CsrfClient
from tests.integration.catalog_factories import add_product
from tests.integration.imports_support import (
    COLUMNS,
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


async def run_import(
    client: CsrfClient, settings: Settings, content: str | bytes, **options: Any
) -> dict[str, Any]:
    report = (await upload(client, content, **options)).json()
    accepted = (await confirm(client, report["upload_id"])).json()
    await work(settings)
    return dict((await client.get(f"{IMPORTS}/{accepted['id']}")).json())


async def test_duplicates_are_found_by_gtin_then_brand_and_mpn_and_never_merged(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with database.session() as session:
        laptops = (await session.scalars(select(Category))).one()
        acme = Brand(slug="acme", name="Acme")
        session.add(acme)
        await session.flush()
        await add_product(
            session, laptops, brand=acme, sku="OLD-1", slug="old-1", gtin="4006381333931"
        )
        await add_product(session, laptops, brand=acme, sku="OLD-2", slug="old-2", mpn="SHARED-MPN")
        await session.commit()
    rows = [
        row(1, gtin="4006381333931"),  # file row 2: GTIN of OLD-1
        row(2, mpn="SHARED-MPN"),  # file row 3: brand + MPN of OLD-2
        row(3, gtin="036000291452"),  # file row 4: new and valid
        row(4, gtin="036000291452"),  # file row 5: repeats row 4's GTIN inside the file
        row(5),  # file row 6: new
    ]
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        report = (await upload(client, csv_text(rows))).json()
        kinds = {(i["row"], i["kind"], i["field"]) for i in report["issues"]}
        assert kinds == {
            (2, "duplicate", "gtin"),
            (3, "duplicate", "mpn"),
            (5, "duplicate", "gtin"),
        }
        assert report["summary"]["duplicate_rows"] == 3
        assert report["summary"]["would_create"] == 2
        accepted = (await confirm(client, report["upload_id"])).json()
        await work(database_settings)
        detail = (await client.get(f"{IMPORTS}/{accepted['id']}")).json()
    await database.dispose()
    assert detail["counts"]["created"] == 2
    assert detail["counts"]["skipped"] == 3
    assert detail["counts"]["failed"] == 0
    assert detail["status"] == "succeeded"  # duplicates are skipped, not failures
    assert product_count(clean_tables) == 4  # 2 existing + 2 new
    assert fetch(clean_tables, "SELECT count(*) FROM products WHERE gtin = '4006381333931'") == [
        (1,)
    ]


async def test_an_existing_import_product_is_updated_not_duplicated(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        await run_import(client, database_settings, csv_text([row(1)]))
        changed = row(1, name="Renamed Laptop", **{"spec.ram_gb": 32})
        detail = await run_import(client, database_settings, csv_text([changed]))
    await database.dispose()
    assert detail["counts"] == {"created": 0, "updated": 1, "skipped": 0, "failed": 0}
    assert fetch(clean_tables, "SELECT name, source, last_synced_at IS NOT NULL FROM products") == [
        ("Renamed Laptop", "file-import", True)
    ]
    assert fetch(clean_tables, "SELECT value_numeric FROM product_specs")[0][0] == 32


async def test_a_database_conflict_fails_that_row_only(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with database.session() as session:
        laptops = (await session.scalars(select(Category))).one()
        await add_product(session, laptops, sku="TAKEN-1", slug="taken-1")
        await session.commit()
    columns = [*COLUMNS, "sku"]
    rows = [row(1, sku="TAKEN-1"), row(2, sku="FRESH-2"), row(3, sku="FRESH-3")]
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        detail = await run_import(client, database_settings, csv_text(rows, columns))
        errors = (await client.get(f"{IMPORTS}/{detail['id']}/errors")).json()["items"]
    await database.dispose()
    assert detail["status"] == "partially_succeeded"
    assert detail["counts"] == {"created": 2, "updated": 0, "skipped": 0, "failed": 1}
    assert [(e["row"], e["kind"]) for e in errors] == [(2, "conflict")]
    assert product_count(clean_tables) == 3


async def test_retrying_a_failed_import_creates_a_linked_attempt_visible_in_history(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        failed = await run_import(client, database_settings, csv_text([row(1, price_cents="x")]))
        assert failed["status"] == "failed"
        assert failed["can_retry"] is True
        retry = await client.post(f"{IMPORTS}/{failed['id']}/retry")
        assert retry.status_code == 202
        assert retry.json()["retry_of"] == failed["id"]
        await work(database_settings)
        history = (await client.get(IMPORTS)).json()
        again = (await client.get(f"{IMPORTS}/{failed['id']}")).json()
        done = (await client.get(f"{IMPORTS}/{retry.json()['id']}")).json()
        by_status = (await client.get(f"{IMPORTS}?status=failed")).json()
    await database.dispose()
    assert {i["id"] for i in history["items"]} == {failed["id"], retry.json()["id"]}  # AC-024
    assert again["retried_by"] == [retry.json()["id"]]
    assert done["status"] == "failed"  # the file is still invalid: a new attempt, same outcome
    assert [i["id"] for i in by_status["items"]] == [retry.json()["id"], failed["id"]]


async def test_a_succeeded_import_cannot_be_retried(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        done = await run_import(client, database_settings, csv_text([row(1)]))
        refused = await client.post(f"{IMPORTS}/{done['id']}/retry")
    await database.dispose()
    assert (refused.status_code, refused.json()["code"]) == (409, "import_not_retryable")
    assert done["can_retry"] is False


async def test_json_files_import_and_error_rows_export_as_safe_csv(
    database_settings: Settings, clean_tables: Engine
) -> None:
    database = Database(database_settings)
    await make_catalog(database)
    records = [
        {**row(1), "gtin": None, "spec.ram_gb": 8},
        {**row(2), "spec.=HYPERLINK(1)": 5},
        {**row(3), "category": "no-such-category"},
    ]
    body = json.dumps({"products": records})
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        detail = await run_import(
            client, database_settings, body, filename="p.json", content_type="application/json"
        )
        export = await client.get(f"{IMPORTS}/{detail['id']}/errors.csv")
    await database.dispose()
    assert detail["counts"] == {"created": 1, "updated": 0, "skipped": 0, "failed": 2}
    assert export.headers["content-type"].startswith("text/csv")
    assert export.headers["content-disposition"].startswith("attachment")
    cells = [c for line in csv.reader(io.StringIO(export.text)) for c in line]
    assert cells[:4] == ["row", "kind", "field", "reason"]
    assert len(cells) == 4 * 3  # header and the two rejected rows
    assert not [c for c in cells if c.startswith(("=", "+", "-", "@"))]
    assert product_count(clean_tables) == 1
