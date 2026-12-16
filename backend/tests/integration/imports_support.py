"""Helpers for the product import tests: catalog setup, CSV building, uploads and a worker."""

from __future__ import annotations

import asyncio
import csv
import io
import random
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx2 as httpx
from sqlalchemy import Engine, text

from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.product_data.mock import MockProductData
from app.integrations.product_data.port import ProductDataSource
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS, import_products_handler
from app.platform.jobs import JobRegistry, JobRepository, RetryPolicy, Worker
from tests.integration.admin_support import ADMIN
from tests.integration.auth_support import CsrfClient
from tests.integration.catalog_factories import add_attribute, add_category

IMPORTS = f"{ADMIN}/imports"
COLUMNS = ["external_id", "name", "brand", "category", "price_cents", "gtin", "mpn", "spec.ram_gb"]
POLICY = RetryPolicy(max_attempts=2, base_seconds=0.01, cap_seconds=0.02, max_total_seconds=3600)


def row(n: int, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "external_id": f"ext-{n}",
        "name": f"Imported Laptop {n}",
        "brand": "Acme",
        "category": "laptops",
        "price_cents": 100_000 + n,
        "gtin": "",
        "mpn": f"MPN-{n}",
        "spec.ram_gb": 16,
    }
    return {**base, **over}


def csv_text(rows: Sequence[dict[str, Any]], columns: Sequence[str] = COLUMNS) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(columns), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


async def make_catalog(database: Database) -> None:
    """A `laptops` category with a numeric `ram_gb` attribute (CI database is empty)."""
    async with database.session() as session:
        laptops = await add_category(session, "laptops")
        await add_attribute(session, laptops, "ram_gb", "numeric")
        await session.commit()


async def upload(
    client: CsrfClient,
    content: str | bytes,
    filename: str = "products.csv",
    content_type: str = "text/csv",
    source: str = "file-import",
) -> httpx.Response:
    data = content.encode() if isinstance(content, str) else content
    return await client.post(
        f"{IMPORTS}/dry-runs",
        params={"filename": filename, "source": source},
        content=data,
        headers={"Content-Type": content_type},
    )


async def confirm(client: CsrfClient, upload_id: int) -> httpx.Response:
    return await client.post(IMPORTS, json={"upload_id": upload_id})


async def work(
    settings: Settings,
    handler_batch: int = 100,
    parser: ProductDataSource | None = None,
    *,
    wait: float = 0.0,
    limit: int | None = None,
) -> int:
    """Run queued jobs with the real import handler until none is due; returns jobs run.
    With `wait`, keeps polling that long for jobs that are backing off before a retry;
    `limit` stops after that many runs."""
    database = Database(settings)
    registry = JobRegistry()
    registry.register(
        JOB_IMPORT_PRODUCTS,
        import_products_handler(
            database.sessions, parser or MockProductData(), batch_size=handler_batch, image_hosts=()
        ),
    )
    repository = JobRepository(database.sessions, POLICY, lambda: datetime.now(UTC), random.uniform)
    worker = Worker(repository, registry, worker_id="test-worker", lease_seconds=30)
    ran = 0
    try:
        deadline = time.monotonic() + wait
        while True:
            if limit is not None and ran >= limit:
                break
            if await worker.run_once():
                ran += 1
            elif time.monotonic() >= deadline:
                break
            else:
                await asyncio.sleep(0.02)
    finally:
        await database.dispose()
    return ran


def scalar(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def fetch(engine: Engine, sql: str, **params: Any) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(sql), params)]


def product_count(engine: Engine) -> int:
    return int(scalar(engine, "SELECT count(*) FROM products"))
