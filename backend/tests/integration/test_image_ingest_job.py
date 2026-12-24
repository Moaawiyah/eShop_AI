"""The `ingest_image` handler with PostgreSQL (SHOP-062): provenance, licence, idempotency.

The fetch itself is covered in `tests/integrations/test_image_ingest*.py`; here the ingestor
runs over a mock transport so no socket is opened.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.storage.ingest import ImageIngestor
from app.integrations.storage.memory import MemoryStorage
from app.modules.catalog.presenters import image_url
from app.modules.imports.images import ingest_image_handler
from app.platform.jobs import JobContext, PermanentJobError, TransientJobError
from app.platform.outbound_policy import Decision
from tests.integration.catalog_factories import add_category, add_product
from tests.integrations.image_support import IMAGE_URL, make_ingestor, serve_png
from tests.integrations.support import RecordingPolicy

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
LICENSES = ["cc0-1.0", "cc-by-4.0"]


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    try:
        yield database
    finally:
        await database.dispose()


async def make_product(database: Database) -> int:
    async with database.session() as session, session.begin():
        product = await add_product(session, await add_category(session))
        return product.id


def context(product_id: int, **payload: Any) -> JobContext:
    body = {
        "product_id": product_id,
        "source_url": IMAGE_URL,
        "license": "CC-BY-4.0",
        "attribution": "Synthetic Fixture Studio",
        "alt_text": "A gradient",
        **payload,
    }
    return JobContext(1, "ingest_image", body, attempt=1, correlation_id="c")


def handler(database: Database, ingestor: ImageIngestor | None) -> Any:
    return ingest_image_handler(
        database.sessions,
        ingestor,
        MemoryStorage(),
        permitted_licenses=LICENSES,
        clock=lambda: NOW,
    )


async def images(database: Database) -> list[dict[str, Any]]:
    async with database.session() as session:
        rows = await session.execute(text("SELECT * FROM product_images ORDER BY position, id"))
        return [dict(row._mapping) for row in rows]


async def test_ingestion_records_provenance_with_the_stored_hash(database: Database) -> None:
    product_id = await make_product(database)
    ingestor, harness, storage = make_ingestor(serve_png)
    result = await handler(database, ingestor)(context(product_id))
    assert result.summary == {"ingested": 1, "unchanged": 0}
    (row,) = await images(database)
    key = next(iter(storage.objects))
    assert row["storage_key"] == key
    assert row["storage_key"].startswith(f"products/{product_id}/")
    assert row["license"] == "cc-by-4.0"
    assert row["attribution"] == "Synthetic Fixture Studio"
    assert row["source_url"] == IMAGE_URL
    assert row["fetched_at"] == NOW
    assert row["sha256"] == key.split("/")[-1].split(".")[0]
    assert len(row["source_url_hash"]) == 64
    assert row["position"] == 0
    assert len(harness.requests) == 1
    assert image_url(key) == f"/api/v1/media/{key}"


async def test_ingestion_is_idempotent_per_product_and_source_url(database: Database) -> None:
    product_id = await make_product(database)
    ingestor, harness, _ = make_ingestor(serve_png)
    run = handler(database, ingestor)
    await run(context(product_id))
    again = await run(context(product_id))
    assert again.summary == {"ingested": 0, "unchanged": 1}
    assert len(await images(database)) == 1
    assert len(harness.requests) == 1  # the repeat did not even fetch


async def test_another_source_url_appends_the_next_position(database: Database) -> None:
    product_id = await make_product(database)
    ingestor, _, _ = make_ingestor(serve_png)
    run = handler(database, ingestor)
    await run(context(product_id))
    await run(context(product_id, source_url=f"{IMAGE_URL}?v=2"))
    assert [row["position"] for row in await images(database)] == [0, 1]


@pytest.mark.parametrize("licence", ["", "proprietary", "CC-BY-NC-4.0", "all-rights-reserved"])
async def test_images_without_a_permitted_licence_are_rejected_before_any_fetch(
    database: Database, licence: str
) -> None:
    product_id = await make_product(database)
    ingestor, harness, storage = make_ingestor(serve_png)
    with pytest.raises(PermanentJobError):
        await handler(database, ingestor)(context(product_id, license=licence))
    assert harness.requests == []
    assert storage.objects == {}
    assert await images(database) == []


async def test_missing_licence_attribution_or_url_is_rejected(database: Database) -> None:
    product_id = await make_product(database)
    ingestor, harness, _ = make_ingestor(serve_png)
    run = handler(database, ingestor)
    for field in ("license", "attribution", "source_url"):
        bad = context(product_id)
        bad.payload.pop(field)
        with pytest.raises(PermanentJobError):
            await run(bad)
    for bad_id in (None, 0, -1, "1", True):
        invalid = context(product_id)
        invalid.payload["product_id"] = bad_id
        with pytest.raises(PermanentJobError):
            await run(invalid)
    assert harness.requests == []


async def test_unknown_product_is_a_permanent_failure_without_a_fetch(database: Database) -> None:
    ingestor, harness, _ = make_ingestor(serve_png)
    with pytest.raises(PermanentJobError):
        await handler(database, ingestor)(context(999_999))
    assert harness.requests == []


async def test_flag_off_means_no_ingestor_and_nothing_is_fetched(database: Database) -> None:
    product_id = await make_product(database)
    with pytest.raises(PermanentJobError, match="disabled"):
        await handler(database, None)(context(product_id))
    assert await images(database) == []


async def test_gatekeeper_denial_makes_zero_requests_and_records_nothing(
    database: Database,
) -> None:
    product_id = await make_product(database)
    policy = RecordingPolicy(Decision.deny("provider_disabled"))
    ingestor, harness, _ = make_ingestor(serve_png, policy=policy)
    with pytest.raises(PermanentJobError, match="provider_disabled"):
        await handler(database, ingestor)(context(product_id))
    assert harness.requests == []
    assert await images(database) == []


async def test_gatekeeper_quota_denial_with_a_retry_time_is_retried_later(
    database: Database,
) -> None:
    product_id = await make_product(database)
    policy = RecordingPolicy(Decision.deny("quota_minute", retry_after_seconds=30))
    ingestor, harness, _ = make_ingestor(serve_png, policy=policy)
    with pytest.raises(TransientJobError):
        await handler(database, ingestor)(context(product_id))
    assert harness.requests == []


async def test_non_allow_listed_host_and_metadata_redirect_are_permanent_failures(
    database: Database,
) -> None:
    product_id = await make_product(database)
    ingestor, harness, _ = make_ingestor(serve_png)
    with pytest.raises(PermanentJobError):
        await handler(database, ingestor)(
            context(product_id, source_url="https://evil.example.net/a.png")
        )
    assert harness.requests == []

    def redirect(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "http://169.254.169.254/x"})

    redirecting, _, _ = make_ingestor(redirect)
    with pytest.raises(PermanentJobError):
        await handler(database, redirecting)(context(product_id))
    assert await images(database) == []


async def test_bad_images_are_permanent_and_server_errors_transient(database: Database) -> None:
    product_id = await make_product(database)
    html, _, storage = make_ingestor(
        lambda r: httpx2.Response(200, content=b"<html>", headers={"content-type": "image/png"})
    )
    with pytest.raises(PermanentJobError, match="rejected"):
        await handler(database, html)(context(product_id))
    unavailable, _, _ = make_ingestor(lambda r: httpx2.Response(503))
    with pytest.raises(TransientJobError):
        await handler(database, unavailable)(context(product_id))
    assert storage.objects == {}
    assert await images(database) == []


async def test_database_rejects_malformed_hashes(database: Database) -> None:
    product_id = await make_product(database)
    async with database.session() as session:
        with pytest.raises(IntegrityError, match="hashes_are_sha256"):
            await session.execute(
                text(
                    "INSERT INTO product_images (product_id, storage_key, license, attribution,"
                    " alt_text, position, sha256) VALUES (:p, 'k', 'l', 'a', 't', 5, 'nothex')"
                ),
                {"p": product_id},
            )
