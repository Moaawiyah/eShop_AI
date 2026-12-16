"""Scheduled guest-cart cleanup (SHOP-052, ADR-0016).

A guest cart (`carts.guest_token_hash` set, no user) is keyed on the guest session's hash.
When the visitor never returns, the session expires in Redis but the cart row would stay
forever. This job deletes guest carts not touched for `max_age` (their items cascade), in
bounded batches that each commit on their own. Customer carts and wishlists are never
touched. Idempotent: a second run finds nothing older than the cutoff.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.cart.repository import CartRepository
from app.platform.jobs import JobContext, JobHandler, JobResult

JOB_GUEST_CART_CLEANUP = "cleanup.guest_carts"
BATCH_SIZE = 500


async def purge_stale_guest_carts(
    sessions: async_sessionmaker[AsyncSession], cutoff: datetime, batch_size: int = BATCH_SIZE
) -> int:
    """Delete guest carts last updated before `cutoff`; returns how many were removed."""
    total = 0
    while True:
        async with sessions() as session, session.begin():
            deleted = await CartRepository(session).delete_stale_guest_carts(cutoff, batch_size)
        total += deleted
        if deleted < batch_size:
            return total


def guest_cart_cleanup_handler(
    sessions: async_sessionmaker[AsyncSession],
    max_age: timedelta,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobHandler:
    async def handle(_: JobContext) -> JobResult:
        removed = await purge_stale_guest_carts(sessions, clock() - max_age)
        return JobResult(summary={"guest_carts_removed": removed})

    return handle
