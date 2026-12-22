"""A small `realworld` catalog in the test database: fictional brands, the real pipeline.

The manifest goes through `app.realworld.import_manifest`, the `import_products` job and the
`ingest_image` job over a mock transport, exactly as the operator commands run them."""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
from sqlalchemy import Engine, text

from app import realworld
from app.core.settings import Settings
from app.database.engine import Database
from app.integrations.product_data.mock import MockProductData
from app.integrations.product_data.realworld import load_manifest
from app.modules.catalog.profile import REALWORLD_PROFILE
from app.modules.catalog.realworld_taxonomy import realworld_categories
from app.modules.catalog.seeding import TaxonomySeeder
from app.modules.imports.handler import JOB_IMPORT_PRODUCTS, import_products_handler
from app.modules.imports.images import JOB_INGEST_IMAGE, ingest_image_handler
from app.platform.jobs import JobQueue, JobRegistry, JobRepository, RetryPolicy, Worker
from tests.integrations.image_support import make_ingestor, serve_png
from tests.integrations.support import HOST
from tests.unit.realworld_records import document, fact, photograph, record

POLICY = RetryPolicy(max_attempts=2, base_seconds=0.01, cap_seconds=0.02, max_total_seconds=3600)
PHOTO_URL = f"https://{HOST}/thumb/strider.png"
OPERATOR = "catalog-operator@example.test"
Files = dict[str, tuple[bytes, str]]


def realworld_settings(base: Settings, **over: Any) -> Settings:
    values = {"catalog_profile": "realworld", "catalog_image_hosts": [HOST], **over}
    return base.model_copy(update=values)


def headphones(model: str = "Strider 7", hours: int = 30, **over: Any) -> dict[str, Any]:
    specs = {
        "battery_hours": fact(hours, f"Battery life: up to {hours} hours"),
        "noise_cancelling": fact(True, "Active noise cancelling", note="Stated by this text"),
    }
    return record(model, **{"specs": specs, "mpn": f"VX-{model}", **over})


def monitor(model: str = "Pane 27", **over: Any) -> dict[str, Any]:
    specs = {
        "screen_size_in": fact(27, "Diagonal 27 in"),
        "resolution": fact("2560 x 1440", "2560 x 1440 pixels"),
        "brightness_cdm2": fact(350, "350 cd/m2"),
    }
    return record(
        model,
        **{
            "brand": "Arcwave",
            "external_id": f"rw-arcwave-{model.lower().replace(' ', '-')}",
            "name": f"Arcwave {model} Monitor",
            "category": "monitors",
            "description": "A 27-inch monitor with a 2560 x 1440 panel.",
            "specs": specs,
            **over,
        },
    )


def with_photo(item: dict[str, Any], **over: Any) -> dict[str, Any]:
    return {**item, "photograph": photograph(url=PHOTO_URL, **over)}


async def seed_taxonomy(database: Database) -> None:
    async with database.session() as session, session.begin():
        await TaxonomySeeder(session, realworld_categories()).seed()


def add_operator(engine: Engine, role: str | None = "administrator") -> None:
    with engine.begin() as conn:
        user = conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash)"
                " VALUES (:email, 'Operator', :hash) RETURNING id"
            ),
            {"email": OPERATOR, "hash": "x" * 97},  # cannot sign in
        ).scalar_one()
        if role is not None:
            conn.execute(
                text("INSERT INTO user_roles (user_id, role) VALUES (:user, :role)"),
                {"user": user, "role": role},
            )


async def run_import(
    database: Database, settings: Settings, folder: Path, *records: dict[str, Any]
) -> int:
    (folder / "catalog.json").write_text(json.dumps(document(*records)), "utf-8")
    async with database.session() as session:
        return await realworld.import_manifest(session, settings, load_manifest(folder), OPERATOR)


async def work(
    database: Database,
    settings: Settings,
    files: Files | None = None,
    serve: Callable[[httpx2.Request], Any] = serve_png,
    *,
    downloads: bool = True,
) -> list[httpx2.Request]:
    """Run every queued job; returns the image requests that were made."""
    ingestor, harness, own = make_ingestor(serve)
    if files is not None:  # the same media folder across several imports
        own.objects = files
    registry = JobRegistry()
    registry.register(
        JOB_IMPORT_PRODUCTS,
        import_products_handler(
            database.sessions,
            MockProductData(),
            batch_size=10,
            image_hosts=settings.catalog_image_hosts,
            profile=REALWORLD_PROFILE,
            photograph_queue=JobQueue(POLICY),
        ),
    )
    registry.register(
        JOB_INGEST_IMAGE,
        ingest_image_handler(
            database.sessions,
            ingestor if downloads else None,
            own,
            permitted_licenses=["cc-by-4.0", "cc-by-sa-4.0"],
        ),
    )
    repository = JobRepository(database.sessions, POLICY, lambda: datetime.now(UTC), random.uniform)
    worker = Worker(repository, registry, worker_id="realworld-test", lease_seconds=30)
    while await worker.run_once():
        pass
    return harness.requests


async def load_catalog(
    database: Database,
    settings: Settings,
    folder: Path,
    *records: dict[str, Any],
    files: Files | None = None,
    serve: Callable[[httpx2.Request], Any] = serve_png,
) -> list[httpx2.Request]:
    """Import `records` completely and give new products their simulated stock."""
    assert await run_import(database, settings, folder, *records) == 0
    requests = await work(database, settings, files, serve)
    async with database.session() as session:
        await realworld.simulate_stock(session)
    return requests
