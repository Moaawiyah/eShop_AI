"""The verified manifest through the existing pipeline (SHOP-128, ADR-0029, AC-058, AC-059)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from fixture_server.images import png
from sqlalchemy import Engine, text

from app import seed
from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import ProductImageIngest
from app.modules.catalog.import_models import ImportImage
from app.modules.catalog.realworld_audit import CatalogAuditor
from app.modules.imports.images import JOB_INGEST_IMAGE, photograph_ref
from app.modules.imports.photographs import ingest_payload
from app.platform.jobs import JobQueue
from tests.integration.catalog_factories import add_category, add_product
from tests.integration.imports_support import fetch, scalar
from tests.integration.realworld_support import (
    PHOTO_URL,
    POLICY,
    Files,
    add_operator,
    headphones,
    load_catalog,
    monitor,
    realworld_settings,
    run_import,
    seed_taxonomy,
    with_photo,
    work,
)
from tests.integrations.image_support import image_response, serve_png
from tests.integrations.support import HOST

pytestmark = pytest.mark.anyio


@pytest.fixture
def settings(database_settings: Settings) -> Settings:
    return realworld_settings(database_settings)


@pytest.fixture
async def database(clean_tables: Engine, settings: Settings) -> AsyncIterator[Database]:
    database = Database(settings)
    await seed_taxonomy(database)
    add_operator(clean_tables)
    try:
        yield database
    finally:
        await database.dispose()


async def test_products_are_active_with_their_sources_and_a_stored_photograph(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    requests = await load_catalog(database, settings, tmp_path, with_photo(headphones()), monitor())
    assert len(requests) == 1  # one photograph, fetched by the worker only
    rows = fetch(
        migrated,
        "SELECT name, status, source, source_name, source_url, verified_on::text, rating_count"
        " FROM products ORDER BY name",
    )
    assert [(r[1], r[2], r[3], r[5], r[6]) for r in rows] == [
        ("active", "realworld", "Vexel specifications", "2026-12-22", 0)
    ] * 2
    assert scalar(migrated, "SELECT count(*) FROM product_specs WHERE source_url IS NULL") == 0
    ((key, licence, credit, page),) = fetch(
        migrated, "SELECT storage_key, license, attribution, source_page_url FROM product_images"
    )
    assert str(key).startswith("products/")  # stored, never hotlinked
    assert (licence, page) == ("cc-by-4.0", "https://commons.example.org/wiki/File:Photo.jpg")
    assert credit == "Pat Example / CC BY 4.0, via Wikimedia Commons"


async def test_a_repeated_import_changes_and_fetches_nothing(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    items = (with_photo(headphones()), monitor())
    await load_catalog(database, settings, tmp_path, *items)
    state = "SELECT id, name, price_cents, updated_at FROM products ORDER BY id"
    before = fetch(migrated, state), fetch(migrated, "SELECT * FROM inventory_items ORDER BY 1")
    assert await load_catalog(database, settings, tmp_path, *items) == []
    after = fetch(migrated, state), fetch(migrated, "SELECT * FROM inventory_items ORDER BY 1")
    assert after == before
    (last,) = fetch(
        migrated,
        "SELECT created_count, updated_count, skipped_count, failed_count FROM import_jobs"
        " ORDER BY id DESC LIMIT 1",
    )
    assert last == (0, 0, 2, 0)


async def test_a_corrected_manifest_withdraws_facts_and_photographs(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    await load_catalog(database, settings, tmp_path, with_photo(headphones()))
    corrected = headphones(hours=28, mpn=None)
    del corrected["specs"]["noise_cancelling"]
    await load_catalog(database, settings, tmp_path, corrected)
    specs = fetch(migrated, "SELECT value_numeric FROM product_specs")
    assert [int(value) for (value,) in specs] == [28]
    assert fetch(migrated, "SELECT mpn FROM products") == [(None,)]
    assert scalar(migrated, "SELECT count(*) FROM product_images") == 0


async def test_a_withdrawn_photograph_is_deleted_and_can_be_restored(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    shown = with_photo(headphones())
    await load_catalog(database, settings, tmp_path, shown, files=files)
    assert len(files) == 1
    await load_catalog(database, settings, tmp_path, headphones(), files=files)
    assert files == {}  # nobody can fetch it by its address any more
    assert len(await load_catalog(database, settings, tmp_path, shown, files=files)) == 1
    keys = [key for (key,) in fetch(migrated, "SELECT storage_key FROM product_images")]
    assert keys == list(files)


def serve_other(_: httpx2.Request) -> httpx2.Response:
    return image_response(png(9, 5))


async def test_a_replaced_photograph_leaves_no_file_behind(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), files=files)
    (old,) = files
    files["products/999/" + "a" * 64 + ".png"] = (b"another product", "image/png")
    changed = with_photo(headphones())
    changed["photograph"]["url"] = f"https://{HOST}/thumb/other.jpg"
    await load_catalog(database, settings, tmp_path, changed, files=files, serve=serve_other)
    ((key,),) = fetch(migrated, "SELECT storage_key FROM product_images")
    assert key != old
    assert set(files) == {key, "products/999/" + "a" * 64 + ".png"}


async def test_a_job_queued_before_the_withdrawal_stores_nothing(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), files=files)
    stale = fetch(migrated, "SELECT payload FROM jobs WHERE job_type = 'ingest_image'")[0][0]
    await load_catalog(database, settings, tmp_path, headphones(), files=files)
    async with database.session() as session, session.begin():
        await JobQueue(POLICY).enqueue(session, JOB_INGEST_IMAGE, stale)
    assert await work(database, settings, files) == []  # not even downloaded
    assert files == {}
    assert scalar(migrated, "SELECT count(*) FROM product_images") == 0


async def test_a_withdrawal_during_the_download_wins(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, headphones(), files=files)
    (product_id,) = fetch(migrated, "SELECT id FROM products")[0]
    payload = ingest_payload(product_id, ImportImage(PHOTO_URL, "cc-by-4.0", "Pat", "Alt"))
    async with database.session() as session, session.begin():
        await ProductImageIngest(session).want(product_id, photograph_ref(payload))
        await JobQueue(POLICY).enqueue(session, JOB_INGEST_IMAGE, payload)

    async def withdraw(request: httpx2.Request) -> httpx2.Response:
        async with database.session() as session, session.begin():
            await ProductImageIngest(session).want(product_id, None)
        return serve_png(request)

    assert len(await work(database, settings, files, serve=withdraw)) == 1
    assert files == {}
    assert scalar(migrated, "SELECT count(*) FROM product_images") == 0


def execute(engine: Engine, sql: str, **params: int) -> None:
    with engine.begin() as connection:
        connection.execute(text(sql), params)


async def test_a_sweep_deletes_only_unused_files_of_its_own_product(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), files=files)
    (used,) = files
    folder = used.rpartition("/")[0]
    other = f"products/999/{'a' * 64}.png"
    files[other] = files[f"{folder}/{'b' * 64}.png"] = (b"x", "image/png")
    (product_id,) = fetch(migrated, "SELECT id FROM products")[0]
    async with database.session() as session, session.begin():
        payload = {"product_id": product_id, "sweep": True}
        await JobQueue(POLICY).enqueue(session, JOB_INGEST_IMAGE, payload)
    await work(database, settings, files, downloads=False)  # needs no network
    assert set(files) == {used, other}


async def test_a_replaced_photograph_goes_even_when_the_new_one_cannot_be_fetched(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), files=files)
    changed = with_photo(headphones())
    changed["photograph"]["url"] = f"https://{HOST}/thumb/gone.jpg"

    def missing(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404)

    await load_catalog(database, settings, tmp_path, changed, files=files, serve=missing)
    assert files == {}
    assert scalar(migrated, "SELECT count(*) FROM product_images") == 0


async def test_a_file_stored_by_a_crashed_job_is_removed_with_the_withdrawal(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), files=files)
    execute(migrated, "DELETE FROM product_images")  # stored, but never recorded
    await load_catalog(database, settings, tmp_path, headphones(), files=files)
    assert files == {}


async def test_an_older_import_that_is_retried_cannot_undo_a_newer_one(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    files: Files = {}
    assert await run_import(database, settings, tmp_path, with_photo(headphones(hours=30))) == 0
    older = scalar(migrated, "SELECT id FROM jobs WHERE job_type = 'import_products'")
    execute(migrated, "UPDATE jobs SET run_at = now() + interval '1 hour' WHERE id = :id", id=older)
    await load_catalog(database, settings, tmp_path, headphones(hours=45), files=files)
    execute(migrated, "UPDATE jobs SET run_at = now() WHERE id = :id", id=older)
    assert await work(database, settings, files) == []  # no download
    assert fetch(
        migrated,
        "SELECT value_numeric::int FROM product_specs s "
        "JOIN category_attributes a ON a.id = s.attribute_id "
        "WHERE a.key = 'battery_hours'",
    ) == [(45,)]
    assert scalar(migrated, "SELECT count(*) FROM product_images") == 0
    statuses = fetch(migrated, "SELECT status FROM import_jobs ORDER BY id")
    assert statuses == [("failed",), ("succeeded",)]
    reason = scalar(migrated, "SELECT reason FROM import_job_errors")
    assert "newer verified import" in reason


async def test_a_corrected_credit_updates_the_stored_photograph(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    await load_catalog(database, settings, tmp_path, with_photo(headphones()))
    fixed = with_photo(headphones(), author="Sam Example", license="cc-by-sa-4.0")
    assert await load_catalog(database, settings, tmp_path, fixed) == []  # no second download
    assert fetch(migrated, "SELECT license, attribution FROM product_images") == [
        ("cc-by-sa-4.0", "Sam Example / CC BY-SA 4.0, via Wikimedia Commons")
    ]


async def test_a_product_with_a_known_identifier_is_not_imported_twice(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    await load_catalog(database, settings, tmp_path, headphones(gtin="4006381333931"))
    again = headphones("Strider 7 Renamed", mpn="VX-Strider 7", gtin="4006381333931")
    await load_catalog(database, settings, tmp_path, again)
    assert scalar(migrated, "SELECT count(*) FROM products") == 1
    assert scalar(migrated, "SELECT skipped_count FROM import_jobs ORDER BY id DESC LIMIT 1") == 1


async def test_an_unknown_attribute_refuses_the_whole_manifest(
    database: Database, settings: Settings, migrated: Engine, tmp_path: Path
) -> None:
    wrong = headphones()
    wrong["specs"]["warp_factor"] = wrong["specs"]["battery_hours"]
    assert await run_import(database, settings, tmp_path, wrong, monitor()) == 1
    await work(database, settings)
    assert scalar(migrated, "SELECT count(*) FROM products") == 0


async def test_the_import_needs_a_back_office_account(
    clean_tables: Engine, settings: Settings, tmp_path: Path
) -> None:
    database = Database(settings)
    try:
        await seed_taxonomy(database)
        add_operator(clean_tables, role=None)
        assert await run_import(database, settings, tmp_path, monitor()) == 1
        assert scalar(clean_tables, "SELECT count(*) FROM import_files") == 0
    finally:
        await database.dispose()


async def test_the_audit_reports_counts_and_every_broken_rule(
    database: Database, settings: Settings, tmp_path: Path
) -> None:
    await load_catalog(database, settings, tmp_path, with_photo(headphones()), monitor())
    async with database.session() as session:
        clean = await CatalogAuditor(session).run()
    assert clean.problems == []
    assert (clean.active_products, clean.active_with_photograph, clean.brands) == (2, 1, 2)
    assert clean.by_department["audio"] == {"products": 1, "with_photograph": 1}
    assert clean.by_department["tvs-monitors"] == {"products": 1, "with_photograph": 0}
    async with database.session() as session, session.begin():
        await add_product(session, await add_category(session, "extra"), source="demo")
    async with database.session() as session:
        assert set((await CatalogAuditor(session).run()).problems) >= {
            "products_without_source",
            "synthetic_products",
        }


async def test_the_taxonomy_seed_refuses_a_database_with_synthetic_products(
    clean_tables: Engine, settings: Settings
) -> None:
    assert await seed.seed_realworld(settings) == 0
    assert await seed.seed_realworld(settings) == 0  # idempotent
    database = Database(settings)
    try:
        async with database.session() as session, session.begin():
            await add_product(session, await add_category(session, "extra"), source="demo")
    finally:
        await database.dispose()
    assert await seed.seed_realworld(settings) == seed.EXIT_REFUSED
