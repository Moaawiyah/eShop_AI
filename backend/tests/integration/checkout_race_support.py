"""Hold one checkout between reading its cart and finishing, and see who has to wait."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import Engine

from app.modules.inventory import InventoryService
from tests.integration.commerce_support import scalar

BLOCKED = (
    "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid "
    "WHERE NOT l.granted AND a.datname = current_database()"
)


@asynccontextmanager
async def paused_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[tuple[asyncio.Event, asyncio.Event]]:
    """The first checkout stops before the stock lock (its cart lines are already read):
    yields `(paused, release)`. Later checkouts run normally."""
    paused, release = asyncio.Event(), asyncio.Event()
    original = InventoryService.lock_and_check

    async def pausing(self: InventoryService, requested: Mapping[int, int]) -> list[int]:
        if not paused.is_set():
            paused.set()
            await release.wait()
        return await original(self, requested)

    monkeypatch.setattr(InventoryService, "lock_and_check", pausing)
    try:
        yield paused, release
    finally:
        release.set()


async def done_or_blocked(task: asyncio.Task[Any], engine: Engine) -> str:
    """ "blocked" once a database lock wait appears, "done" if the request finished first."""
    async with asyncio.timeout(10):
        while not task.done():
            if scalar(engine, BLOCKED):
                return "blocked"
            await asyncio.sleep(0.02)
    return "done"
