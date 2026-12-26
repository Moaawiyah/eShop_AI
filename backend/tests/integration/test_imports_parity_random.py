"""Generated files (fixed seeds, no extra dependency): keys are drawn from small pools so that
rows collide, release and re-take them; the plan must equal the import at any batch size and
any size of the dry run's own chunks."""

from __future__ import annotations

import random
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from app.modules.catalog import CatalogImportWriter, import_writer
from app.modules.catalog.import_keys import gtin14
from app.modules.catalog.import_models import ImportAction, ProductUpsert, RowOutcome
from app.modules.imports.gtin import gtin_check_digit
from tests.integration.catalog_factories import add_attribute, add_category
from tests.integration.imports_parity_support import change
from tests.integration.imports_support import fetch, make_catalog
from tests.integration.test_catalog_import_writer import upsert

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
BRANDS = ["Acme", "Bolt", "Core"]
CATEGORIES = ["laptops", "desktops"]
CODES = [f"{n}{gtin_check_digit(n)}" for n in (f"{400000000000 + i}" for i in range(30))]
MPNS = [f"M{i}" for i in range(8)]
Keys = dict[str, tuple[str | None, tuple[str, str] | None]]  # external ID -> GTIN, brand + MPN


@pytest.fixture
async def database(clean_tables: Engine, database_settings: Settings) -> AsyncIterator[Database]:
    database = Database(database_settings)
    await make_catalog(database)
    async with database.session() as session:
        desktops = await add_category(session, "desktops")
        await add_attribute(session, desktops, "ram_gb", "numeric")
        await session.commit()
    try:
        yield database
    finally:
        await database.dispose()


def existing_rows() -> list[ProductUpsert]:
    """Twelve products that each hold a GTIN and a brand + MPN."""
    return [
        upsert(
            n,
            name=f"Item {n}",
            brand=BRANDS[n % 3],
            gtin=CODES[n - 1],
            mpn=MPNS[n % 8],
            category_slug=CATEGORIES[n % 2],
            price_cents=10_000,
        )
        for n in range(1, 13)
    ]


def generate(seed: int) -> list[ProductUpsert]:
    """Existing products mostly move to free codes; new rows ask for the codes they held."""
    pick = random.Random(seed)  # noqa: S311  (test data, not security)
    moved_to = [None, *CODES[12:], *CODES[:4], f"0{CODES[0]}"]
    wanted = [None, *CODES[:12], f"0{CODES[1]}"]
    return [
        upsert(
            n,
            name=f"Item {pick.randrange(4)} {n % 7}",
            brand=pick.choice(BRANDS),
            gtin=pick.choice(moved_to if n <= 12 else wanted),
            mpn=pick.choice([None, *MPNS]),
            category_slug=pick.choice(CATEGORIES),
            sku=pick.choice([None] * 9 + [f"S-{pick.randrange(3)}"]),
            price_cents=pick.choice([8_000, 10_000, 11_000, 30_000]),
        )
        for n in pick.sample(range(1, 25), k=24)
    ]


def retaken(before: Keys, rows: Sequence[ProductUpsert], found: list[RowOutcome]) -> list[int]:
    """How often a row takes a GTIN, and a brand + MPN, that an earlier row gave up."""
    state, released, again = dict(before), [set[Any](), set[Any]()], [0, 0]
    for row, outcome in zip(rows, found, strict=True):
        if outcome.action not in (ImportAction.CREATED, ImportAction.UPDATED):
            continue
        old = state.get(row.external_id, (None, None))
        mpn = row.mpn or (old[1][1] if old[1] else None)
        gtin = gtin14(row.gtin) if row.gtin else old[0]
        new = (gtin, (row.brand, mpn) if mpn else None)
        for kind in (0, 1):
            if old[kind] != new[kind]:
                again[kind] += new[kind] in released[kind]
                if old[kind]:
                    released[kind].add(old[kind])
        state[row.external_id] = new
    return again


def stored_keys(engine: Engine) -> Keys:
    rows = fetch(
        engine,
        "SELECT p.external_id, p.gtin, b.name, p.mpn FROM products p "
        "JOIN brands b ON b.id = p.brand_id",
    )
    return {e: (gtin14(g) if g else None, (b, m) if m else None) for e, g, b, m in rows}


async def run(database: Database, rows: list[ProductUpsert], batch: int) -> list[RowOutcome]:
    found: list[RowOutcome] = []
    for start in range(0, len(rows), batch):
        async with database.session() as session:
            writer = CatalogImportWriter(session, "feed")
            found += await writer.apply(rows[start : start + batch], NOW)
            await session.commit()
    return found


def verdicts(outcomes: list[RowOutcome]) -> list[tuple[Any, ...]]:
    return [
        (o.row_number, o.action, o.duplicate_kind, o.matched_sku, o.reason, o.price_changed)
        for o in outcomes
    ]


SEEDS = (1, 3, 6, 8, 9, 10, 15, 17, 19, 20, 21, 23)  # each releases and re-takes both keys


@pytest.mark.parametrize("seed", SEEDS)
async def test_the_plan_equals_the_import(
    database: Database, clean_tables: Engine, seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run(database, existing_rows(), 100)
    change(clean_tables, "UPDATE products SET status = 'archived' WHERE id % 5 = 0")
    change(clean_tables, "UPDATE products SET list_price_cents = price_cents WHERE id % 3 = 0")
    before, rows = stored_keys(clean_tables), generate(seed)
    monkeypatch.setattr(import_writer, "PLAN_CHUNK", (1, 3, 7, 500)[seed % 4])
    async with database.session() as session:
        planned = await CatalogImportWriter(session, "feed").plan(rows)
    assert verdicts(await run(database, rows, 1 + seed % 5)) == verdicts(planned)
    assert all(retaken(before, rows, planned))  # a released GTIN and MPN are both taken again
