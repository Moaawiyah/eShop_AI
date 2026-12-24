"""Generated files (fixed seeds, no extra dependency): keys are drawn from small pools so that
rows collide, release and re-take them; the plan must equal the import at any batch size."""

from __future__ import annotations

import random
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_models import ProductUpsert, RowOutcome
from tests.integration.imports_parity_support import CODE, OTHER_CODE, THIRD_CODE, change
from tests.integration.imports_support import make_catalog
from tests.integration.test_catalog_import_writer import upsert

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
GTINS = [None, None, CODE, f"0{CODE}", OTHER_CODE, THIRD_CODE]


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    await make_catalog(database)
    try:
        yield database
    finally:
        await database.dispose()


def generate(seed: int, numbers: range) -> list[ProductUpsert]:
    pick = random.Random(seed)  # noqa: S311  (test data, not security)
    return [
        upsert(
            n,
            name=f"Item {pick.randrange(4)} {n % 7}",
            brand=pick.choice(["Acme", "Bolt", "Core"]),
            gtin=pick.choice(GTINS),
            mpn=pick.choice([None, "M1", "M2", "M3"]),
            sku=pick.choice([None, None, None, f"S-{pick.randrange(6)}"]),
            price_cents=pick.choice([8_000, 10_000, 11_000, 30_000]),
        )
        for n in pick.sample(list(numbers), k=len(numbers))
    ]


async def run(database: Database, rows: list[ProductUpsert], batch: int) -> list[RowOutcome]:
    found: list[RowOutcome] = []
    for start in range(0, len(rows), batch):
        async with database.session() as session:
            writer = CatalogImportWriter(session, "feed")
            found += await writer.apply(rows[start : start + batch], NOW)
            await session.commit()
    return found


def verdicts(outcomes: list[RowOutcome]) -> list[tuple[Any, ...]]:
    return [(o.row_number, o.action, o.duplicate_kind, o.reason, o.price_changed) for o in outcomes]


@pytest.mark.parametrize("seed", range(12))
async def test_the_plan_equals_the_import(
    database: Database, clean_tables: Engine, seed: int
) -> None:
    await run(database, generate(seed, range(1, 13)), 100)
    change(clean_tables, "UPDATE products SET status = 'archived' WHERE id % 5 = 0")
    change(clean_tables, "UPDATE products SET list_price_cents = price_cents WHERE id % 3 = 0")
    rows = generate(seed + 100, range(1, 25))
    async with database.session() as session:
        writer = CatalogImportWriter(session, "feed")
        planned = await writer.plan(rows)
    assert verdicts(await run(database, rows, 1 + seed % 5)) == verdicts(planned)
