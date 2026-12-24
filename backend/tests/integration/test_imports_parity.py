"""The dry run and the import give the same answer for every input (AC-021, FR-IMP-004/005/008,
FR-IMP-010): one table of cases, each run through both."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.settings import Settings
from app.database.engine import Database
from tests.integration.admin_support import signed_in
from tests.integration.auth_support import CsrfClient
from tests.integration.imports_parity_support import (
    CODE,
    OTHER_CODE,
    THIRD_CODE,
    both,
    change,
    history_count,
    item,
    product,
    send,
    verdict,
)
from tests.integration.imports_support import (
    IMPORTS,
    confirm,
    make_catalog,
    work,
)

pytestmark = pytest.mark.anyio
NUL, SURROGATE = "\x00", "\ud800"


@pytest.fixture(autouse=True)
def _stores(live_redis: None) -> None:
    """Sessions need Redis next to PostgreSQL."""


@dataclass(frozen=True)
class Case:
    rows: list[dict[str, Any]]
    expect: dict[str, int]
    issues: list[tuple[int, str, str]] = field(default_factory=list)
    setup: list[dict[str, Any]] = field(default_factory=list)
    sql: str | None = None
    batch: int = 100
    as_json: bool = False
    history: int = 0


ARCHIVE = "UPDATE products SET status = 'archived'"
FILLERS = [item(n) for n in range(10, 13)]
EAN8 = "96385074"
CASES: dict[str, Case] = {
    # m5-01
    "price above the list price": Case(
        setup=[item(1)],
        sql="UPDATE products SET list_price_cents = 11000",
        rows=[item(1, price_cents=12_000)],
        expect=verdict(updated=1),
        history=1,
    ),
    "unchanged price": Case(
        setup=[item(1)], rows=[item(1, name="Renamed")], expect=verdict(updated=1)
    ),
    "large price change applies, as before": Case(
        setup=[item(1)], rows=[item(1, price_cents=90_000)], expect=verdict(updated=1), history=1
    ),
    # m5-06
    "archived product repriced": Case(
        setup=[item(1)],
        sql=ARCHIVE,
        rows=[item(1, price_cents=11_000), item(2)],
        expect=verdict(created=1, failed=1),
        issues=[(2, "conflict", "")],
    ),
    "archived product, same price": Case(
        setup=[item(1)], sql=ARCHIVE, rows=[item(1, name="Renamed")], expect=verdict(updated=1)
    ),
    # m5-04
    "NUL in a specification": Case(
        rows=[item(1, **{"spec.ram_gb": f"1{NUL}"}), item(2)],
        expect=verdict(created=1, failed=1),
        issues=[(1, "invalid", "spec.ram_gb")],
        as_json=True,
    ),
    "surrogate in a name and a description": Case(
        rows=[item(1, name=f"x{SURROGATE}"), item(2, description=f"y{SURROGATE}"), item(3)],
        expect=verdict(created=1, failed=2),
        issues=[(1, "invalid", "name"), (2, "invalid", "description")],
        as_json=True,
    ),
    "surrogate in a specification column name": Case(
        rows=[item(1, **{f"spec.{SURROGATE}": "1"}), item(2)],
        expect=verdict(created=1, failed=1),
        issues=[(1, "invalid", "spec.?")],
        as_json=True,
    ),
    "surrogate in an ignored column": Case(
        rows=[item(1, **{f"note{SURROGATE}": f"{NUL}"})], expect=verdict(created=1), as_json=True
    ),
    "brand without a usable slug": Case(
        rows=[item(1, brand="!!!"), item(2, brand="b" * 90), item(3)],
        expect=verdict(created=1, failed=2),
        issues=[(2, "invalid", "brand"), (3, "invalid", "brand")],
    ),
    # m5-07
    "same GTIN in two lengths, one file": Case(
        rows=[item(1, gtin=CODE), item(2, gtin=f"0{CODE}")],
        expect=verdict(created=1, skipped=1),
        issues=[(3, "duplicate", "gtin")],
    ),
    "same GTIN in two lengths, across files": Case(
        setup=[item(1, gtin=f"0{CODE}")],
        rows=[item(2, gtin=CODE)],
        expect=verdict(skipped=1),
        issues=[(2, "duplicate", "gtin")],
    ),
    "own GTIN in another length": Case(
        setup=[item(1, gtin=CODE)], rows=[item(1, gtin=f"00{CODE}")], expect=verdict(skipped=1)
    ),
    "GTIN-8 against its 12 digits": Case(
        setup=[item(1, gtin=EAN8)],
        rows=[item(2, gtin=EAN8.zfill(12))],
        expect=verdict(skipped=1),
        issues=[(2, "duplicate", "gtin")],
    ),
    "GTIN-8 against its 13 digits": Case(
        setup=[item(1, gtin=EAN8)],
        rows=[item(2, gtin=EAN8.zfill(13))],
        expect=verdict(skipped=1),
        issues=[(2, "duplicate", "gtin")],
    ),
    "14 digits against its GTIN-8": Case(
        setup=[item(1, gtin=EAN8.zfill(14))],
        rows=[item(2, gtin=EAN8)],
        expect=verdict(skipped=1),
        issues=[(2, "duplicate", "gtin")],
    ),
    # C-new-01
    "two rows with one SKU": Case(
        rows=[item(1, sku="SKU-X"), item(2, sku="SKU-X")],
        expect=verdict(created=1, failed=1),
        issues=[(3, "conflict", "")],
    ),
    "two external IDs deriving one SKU": Case(
        rows=[item(1, external_id="a b"), item(2, external_id="a-b")],
        expect=verdict(created=1, failed=1),
        issues=[(3, "conflict", "")],
    ),
    "two rows deriving one address": Case(
        rows=[item(1, name="a", sku="B-C"), item(2, name="a b", sku="C")],
        expect=verdict(created=1, failed=1),
        issues=[(3, "conflict", "")],
    ),
    "brand change keeps a colliding MPN": Case(
        setup=[item(1, mpn="SAME"), item(2, mpn="SAME", brand="Bolt")],
        rows=[{k: v for k, v in item(1, brand="Bolt").items() if k != "mpn"}],
        expect=verdict(skipped=1),
        issues=[(2, "duplicate", "mpn")],
    ),
    "move to a new brand keeps the MPN, then a row claims it": Case(
        setup=[item(1, mpn="K")],
        rows=[item(1, brand="Nova", mpn=""), item(2, brand="Nova", mpn="K")],
        expect=verdict(updated=1, skipped=1),
        issues=[(3, "duplicate", "mpn")],
    ),
    "GTIN released by row 1, reused batches later": Case(
        setup=[item(1, gtin=CODE)],
        rows=[item(1, gtin=OTHER_CODE), *FILLERS, item(2, gtin=CODE)],
        expect=verdict(created=4, updated=1),
        batch=2,
    ),
    "GTIN released and reused within one batch": Case(
        setup=[item(1, gtin=CODE)],
        rows=[item(1, gtin=OTHER_CODE), item(2, gtin=CODE)],
        expect=verdict(created=1, updated=1),
    ),
    "GTIN claimed before it is released": Case(
        setup=[item(1, gtin=CODE)],
        rows=[item(2, gtin=CODE), *FILLERS, item(1, gtin=THIRD_CODE)],
        expect=verdict(created=3, updated=1, skipped=1),
        issues=[(2, "duplicate", "gtin")],
        batch=2,
    ),
    "brand and MPN released, then reused": Case(
        setup=[item(1, mpn="M")],
        rows=[item(1, mpn="N"), item(2, mpn="M")],
        expect=verdict(created=1, updated=1),
    ),
}


@pytest.fixture
async def client(database_settings: Settings, clean_tables: Engine) -> AsyncIterator[CsrfClient]:
    database = Database(database_settings)
    await make_catalog(database)
    await database.dispose()
    async with signed_in(database_settings, clean_tables) as (_, client, _user):
        yield client


@pytest.mark.parametrize("name", CASES)
async def test_dry_run_and_import_agree(
    name: str, client: CsrfClient, database_settings: Settings, clean_tables: Engine
) -> None:
    case = CASES[name]
    if case.setup:
        await both(client, database_settings, clean_tables, case.setup)
    if case.sql:
        change(clean_tables, case.sql)
    counts, issues = await both(
        client, database_settings, clean_tables, case.rows, batch=case.batch, as_json=case.as_json
    )
    assert (counts, issues) == (case.expect, case.issues)
    assert history_count(clean_tables) == case.history


async def test_an_applied_price_clears_a_lower_list_price(
    client: CsrfClient, database_settings: Settings, clean_tables: Engine
) -> None:
    await both(client, database_settings, clean_tables, [item(1)])
    change(clean_tables, "UPDATE products SET list_price_cents = 11000")
    await both(client, database_settings, clean_tables, [item(1, price_cents=12_000)])
    assert product(clean_tables, "ext-1")[1:3] == (12_000, None)


async def test_a_list_price_at_or_above_the_new_price_is_kept(
    client: CsrfClient, database_settings: Settings, clean_tables: Engine
) -> None:
    await both(client, database_settings, clean_tables, [item(1)])
    change(clean_tables, "UPDATE products SET list_price_cents = 15000")
    for cents in (12_000, 15_000):
        await both(client, database_settings, clean_tables, [item(1, price_cents=cents)])
        assert product(clean_tables, "ext-1")[1:3] == (cents, 15_000)


async def test_a_price_changed_after_the_dry_run_is_judged_when_the_import_runs(
    client: CsrfClient, database_settings: Settings, clean_tables: Engine
) -> None:
    await both(client, database_settings, clean_tables, [item(1)])
    report = (await send(client, [item(1, price_cents=12_000)], "file-import", False)).json()
    assert report["summary"]["would_update"] == 1
    change(clean_tables, "UPDATE products SET price_cents = 12000")  # edited meanwhile
    started = (await confirm(client, report["upload_id"])).json()
    await work(database_settings)
    job = (await client.get(f"{IMPORTS}/{started['id']}")).json()
    assert job["counts"] == {"created": 0, "updated": 0, "skipped": 1, "failed": 0}
    assert history_count(clean_tables) == 0  # no history row for an unchanged price


async def test_importing_the_same_file_twice_changes_nothing(
    client: CsrfClient, database_settings: Settings, clean_tables: Engine
) -> None:
    rows = [item(1, gtin=CODE), item(2, sku="SKU-2"), item(3)]
    await both(client, database_settings, clean_tables, rows)
    counts, issues = await both(client, database_settings, clean_tables, rows, batch=1)
    assert (counts, issues) == (verdict(skipped=3), [])
    assert history_count(clean_tables) == 0
