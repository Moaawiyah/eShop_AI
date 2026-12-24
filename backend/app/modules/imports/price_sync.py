"""The `price_sync` job (SHOP-059, FR-IMP-010..013, FR-PLAT-008, AW-04).

One run reprices the products of one slot in the configured statuses
(`PRICE_SYNC_PRODUCT_STATUSES`, active only by default; archived never) from the price source
(the seeded simulator: internal, deterministic, labelled simulated, no network call, so no
Gatekeeper check).

Each decision is taken on the locked product row (product before approval, like every price
writer). A change of at most the threshold applies at once through `CatalogPriceSync` and writes one
`price_history` row; a larger one becomes a pending approval and the price is NOT changed
(never auto-applied). A newer proposal or an applied change supersedes the product's older
pending approval. The whole run is ONE transaction guarded by the unique `slot_start`, so a
retry, a second worker or a repeated request for the slot changes nothing twice. A crash before
the commit rolls the whole run back (nothing is lost or half applied); after it, the slot row is
committed with the changes, so the re-executed job reports `already_ran`. A concurrent execution
waits on the unique slot row, and the transaction first verifies the job lease (`hold_lease`).

Payload: `{"slot": <ISO time>, "trigger": "manual"}` for a manual run; a scheduled run has no
payload and takes its slot from the job idempotency key `schedule:price-sync:<slot>`.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.product_data.models import PriceRecord
from app.integrations.product_data.port import ProductDataSource
from app.modules.catalog import CatalogPriceSync, PriceChangedError, SyncPrice
from app.modules.imports.price_models import PriceChangeApproval, PriceSyncRun
from app.platform.jobs import (
    JobContext,
    JobHandler,
    JobQueue,
    JobResult,
    PermanentJobError,
    hold_lease,
)

logger = logging.getLogger(__name__)
JOB_PRICE_SYNC = "price_sync"
SCHEDULE_NAME = "price-sync"
SourceFactory = Callable[[datetime, Sequence[PriceRecord]], ProductDataSource]
Sessions = async_sessionmaker[AsyncSession]
Fence = Callable[[AsyncSession], Awaitable[None]]


def change_pct(old: int, new: int) -> Decimal:
    """Signed change in percent with two decimals; a zero old price counts as +100%."""
    if old == 0:
        return Decimal("100.00")
    return (Decimal(new - old) * 100 / Decimal(old)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def needs_approval(old: int, new: int, threshold_percent: int) -> bool:
    """True when the change is strictly above the threshold (exactly the threshold applies)."""
    return old == 0 or abs(new - old) * 100 > threshold_percent * old


def parse_slot(raw: object) -> datetime:
    if not isinstance(raw, str):
        raise PermanentJobError("The job has no valid slot.")
    try:
        slot = datetime.fromisoformat(raw)
    except ValueError:
        raise PermanentJobError("The job has no valid slot.") from None
    return slot if slot.tzinfo else slot.replace(tzinfo=UTC)


class PriceSyncRunner:
    def __init__(
        self,
        sessions: Sessions,
        factory: SourceFactory,
        *,
        threshold_percent: int,
        sources: Sequence[str],
        statuses: Sequence[str] = ("active",),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = sessions
        self._factory = factory
        self._threshold = threshold_percent
        self._sources = sources
        self._statuses = statuses
        self._clock = clock

    async def run(
        self,
        job_id: int,
        slot: datetime,
        trigger: str,
        requested_by: int | None,
        fence: Fence | None = None,
    ) -> JobResult:
        async with self._sessions() as session, session.begin():
            if fence is not None:
                await fence(session)  # a stale execution (lease reclaimed) never commits
            run_id = (
                await session.execute(
                    insert(PriceSyncRun)
                    .values(
                        slot_start=slot,
                        trigger=trigger,
                        job_id=job_id,
                        requested_by=requested_by,
                        threshold_percent=self._threshold,
                        source="",
                    )
                    .on_conflict_do_nothing(index_elements=["slot_start"])
                    .returning(PriceSyncRun.id)
                )
            ).scalar_one_or_none()
            if run_id is None:
                return JobResult(summary={"already_ran": True})
            catalog = CatalogPriceSync(session, self._statuses)
            current = await catalog.prices(self._sources)
            source = self._factory(
                slot, [PriceRecord(external_id=p.sku, price_cents=p.price_cents) for p in current]
            )
            records = {r.external_id: r for r in await source.fetch_prices()}
            counts = {"applied": 0, "held": 0, "unchanged": 0}
            for product in current:
                record = records.get(product.sku)
                outcome = await self._one(session, catalog, run_id, product, record, source.name)
                counts[outcome] += 1
            await session.execute(
                update(PriceSyncRun)
                .where(PriceSyncRun.id == run_id)
                .values(
                    source=source.name,
                    simulated=any(r.simulated for r in records.values()),
                    examined_count=len(current),
                    applied_count=counts["applied"],
                    held_count=counts["held"],
                    unchanged_count=counts["unchanged"],
                )
            )
        logger.info("Price sync finished", extra={"run_id": run_id, **counts})
        return JobResult(summary={"run_id": run_id, "examined": len(current), **counts})

    async def _one(
        self,
        session: AsyncSession,
        catalog: CatalogPriceSync,
        run_id: int,
        product: SyncPrice,
        record: PriceRecord | None,
        source: str,
    ) -> str:
        if record is None or record.price_cents == product.price_cents:
            return "unchanged"
        old, new = product.price_cents, record.price_cents
        # Decide on the locked row: a change made since `prices` was read wins over this one,
        # and a stale read supersedes nothing.
        if not await catalog.lock_unchanged(product):
            return "unchanged"  # the next slot decides
        await session.execute(
            update(PriceChangeApproval)
            .where(
                PriceChangeApproval.product_id == product.product_id,
                PriceChangeApproval.status == "pending",
            )
            .values(status="superseded", decided_at=self._clock())
        )
        if needs_approval(old, new, self._threshold):
            session.add(
                PriceChangeApproval(
                    run_id=run_id,
                    product_id=product.product_id,
                    old_cents=old,
                    proposed_cents=new,
                    change_pct=change_pct(old, new),
                    source=source,
                    simulated=record.simulated,
                )
            )
            return "held"
        try:
            changed = await catalog.apply_price(
                product.product_id,
                new,
                source=source,
                simulated=record.simulated,
                now=self._clock(),
                expected_old=old,
            )
        except PriceChangedError:
            return "unchanged"  # edited by hand since it was read: the next slot decides
        return "applied" if changed else "unchanged"


def price_sync_handler(runner: PriceSyncRunner, sessions: Sessions) -> JobHandler:
    async def slot_of(context: JobContext) -> tuple[datetime, str]:
        if "slot" in context.payload:
            return parse_slot(context.payload["slot"]), "manual"
        async with sessions() as session:
            detail = await JobQueue().get(session, context.job_id)
        prefix = f"schedule:{SCHEDULE_NAME}:"
        key = detail.job.idempotency_key if detail else None
        if key is None or not key.startswith(prefix):
            raise PermanentJobError("The job has no slot.")
        return parse_slot(key.removeprefix(prefix)), "scheduled"

    async def handle(context: JobContext) -> JobResult:
        slot, trigger = await slot_of(context)
        return await runner.run(
            context.job_id,
            slot,
            trigger,
            context.actor_id,
            lambda session: hold_lease(session, context),
        )

    return handle
