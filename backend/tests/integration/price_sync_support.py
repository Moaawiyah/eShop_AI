"""Helpers for the price synchronization tests."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine

from app.database.engine import Database
from app.integrations.product_data.models import PriceRecord
from app.modules.imports.price_sync import JOB_PRICE_SYNC, PriceSyncRunner, price_sync_handler
from app.platform.jobs import JobContext, JobQueue, JobResult
from tests.integration.catalog_factories import add_category, add_product
from tests.integration.imports_support import fetch, scalar

SLOT = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
PRICES = "/api/v1/admin/price-sync"


class FixedSource:
    """A price source returning prices by SKU (simulated, no randomness)."""

    name = "simulator"

    def __init__(self, prices: dict[str, int]) -> None:
        self._prices = prices

    async def fetch_products(self) -> list[Any]:
        return []

    async def fetch_prices(self) -> list[PriceRecord]:
        return [
            PriceRecord(external_id=sku, price_cents=cents, simulated=True)
            for sku, cents in self._prices.items()
        ]

    def parse_file(self, filename: str, content: bytes) -> Any:
        raise NotImplementedError


async def make_products(database: Database, prices: dict[str, int]) -> dict[str, int]:
    """Active products by SKU with these prices; returns their IDs."""
    async with database.session() as session:
        category = await add_category(session)
        ids = {}
        for n, (sku, cents) in enumerate(prices.items()):
            product = await add_product(
                session, category, sku=sku, slug=f"p-{n}", name=f"P {n}", price_cents=cents
            )
            ids[sku] = product.id
        await session.commit()
    return ids


def runner(
    database: Database,
    targets: dict[str, int],
    sources: list[str] | None = None,
    statuses: list[str] | None = None,
) -> PriceSyncRunner:
    return PriceSyncRunner(
        database.sessions,
        lambda slot, baseline: FixedSource(targets),
        threshold_percent=30,
        sources=sources or [],
        statuses=statuses or ["active"],
        clock=lambda: SLOT,
    )


async def run_sync(
    database: Database,
    targets: dict[str, int],
    slot: datetime = SLOT,
    sources: list[str] | None = None,
    statuses: list[str] | None = None,
) -> JobResult:
    """Run the handler for `slot` under a real queued job (the run links to its job)."""
    async with database.session() as session:
        queued = await JobQueue().enqueue(session, JOB_PRICE_SYNC, {"slot": slot.isoformat()})
        await session.commit()
    handler = price_sync_handler(runner(database, targets, sources, statuses), database.sessions)
    context = JobContext(queued.job.id, JOB_PRICE_SYNC, {"slot": slot.isoformat()}, 1, "cid")
    return await handler(context)


def price_of(engine: Engine, product_id: int) -> int:
    return int(scalar(engine, "SELECT price_cents FROM products WHERE id = :i", i=product_id))


def history(engine: Engine, product_id: int) -> list[tuple[Any, ...]]:
    return fetch(
        engine,
        "SELECT old_price_cents, new_price_cents, source, simulated FROM price_history "
        "WHERE product_id = :i ORDER BY id",
        i=product_id,
    )


def approvals(engine: Engine, status: str | None = None) -> list[tuple[Any, ...]]:
    sql = "SELECT id, product_id, old_cents, proposed_cents, status FROM price_change_approvals"
    if status:
        return fetch(engine, sql + " WHERE status = :s ORDER BY id", s=status)
    return fetch(engine, sql + " ORDER BY id")
