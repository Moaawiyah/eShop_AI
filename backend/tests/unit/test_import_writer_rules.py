"""Import writer rules that need no database: GTIN lengths, the batch limit that keeps the
lock order, and the reason reported for a row the database refuses (SHOP-055)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog import CatalogImportWriter
from app.modules.catalog.import_keys import gtin14, gtin_forms
from app.modules.catalog.import_models import ImportAction, ProductUpsert, SimilarityPolicy
from app.modules.catalog.import_state import CHUNK, Lookups
from app.modules.imports.gtin import is_valid_gtin

pytestmark = pytest.mark.anyio
EAN8 = "96385074"
ROW = ProductUpsert(
    row_number=2,
    source="feed",
    external_id="e1",
    name="Laptop",
    description=None,
    brand="Acme",
    category_slug="laptops",
    price_cents=100,
    sku=None,
    gtin=None,
    mpn=None,
    status="draft",
    specifications={"ram_gb": Decimal(16)},
    image=None,
)


@pytest.mark.parametrize("length", [8, 12, 13, 14])
def test_every_length_of_a_gtin_8_is_the_same_code(length: int) -> None:
    written = EAN8.zfill(length)
    assert is_valid_gtin(written)
    assert gtin14(written) == "00000096385074"
    assert gtin_forms(written) == [EAN8.zfill(n) for n in (8, 12, 13, 14)]


def test_a_gtin_has_no_form_shorter_than_its_digits() -> None:
    assert gtin_forms("4006381333931") == ["4006381333931", "04006381333931"]


async def test_a_batch_larger_than_one_lock_query_is_refused() -> None:
    writer = CatalogImportWriter(cast("AsyncSession", None), "feed")
    with pytest.raises(ValueError, match="at most"):
        await writer.apply([ROW] * (CHUNK + 1), datetime(2026, 12, 16, tzinfo=UTC))


@asynccontextmanager
async def _savepoint() -> Any:
    yield


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (IntegrityError, "The row conflicts with an existing product."),
        (DataError, "The row has a value the database cannot store."),
    ],
)
async def test_the_reason_names_what_the_database_refused(
    error: type[IntegrityError] | type[DataError], reason: str
) -> None:
    async def refuse(*_: object) -> None:
        raise error("statement", {}, Exception())

    session = cast("AsyncSession", SimpleNamespace(begin_nested=_savepoint))
    outcome = await CatalogImportWriter(session, "feed")._one(
        ROW,
        cast("Any", SimpleNamespace(write=refuse)),
        Lookups(),
        cast("Any", SimpleNamespace(category=lambda _: SimpleNamespace(id=1))),
        apply=True,
    )
    assert (outcome.action, outcome.reason) == (ImportAction.FAILED, reason)


async def test_a_dry_run_looks_for_similar_titles_only_under_brands_that_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[int] = []

    async def record(*_: object, brand_id: int, **__: object) -> None:
        asked.append(brand_id)

    monkeypatch.setattr("app.modules.catalog.import_writer.most_similar", record)
    policy = SimilarityPolicy(threshold=0.6, released=frozenset())
    writer = CatalogImportWriter(cast("AsyncSession", None), "feed", policy)
    lookups = Lookups()
    lookups.brand_id("acme")  # what the preview of an earlier new row leaves behind
    assert await writer._similar(ROW, 1, lookups) is None
    assert asked == []
    lookups.brand_ids["acme"] = 7
    await writer._similar(ROW, 1, lookups)
    assert asked == [7]
