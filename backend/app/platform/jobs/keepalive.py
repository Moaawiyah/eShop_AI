"""What runs beside a job: renewing its lease and showing that the worker is busy (ADR-0016).

Two separate tasks, because they answer different questions. The *lease* says who owns the job and
needs the database; the *beat* says that this process works and must not depend on the database or
on a lock the job itself holds.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)

RETRY_SECONDS = 1.0  # after a failed renewal; far below the lease, so several tries fit into it
MIN_CALL_SECONDS, MAX_CALL_SECONDS = 1.0, 10.0
MAX_BEAT_SECONDS = 10.0
# For a claim or a schedule tick: far above what the server allows them, below the shutdown time.
LOOP_CALL_SECONDS = 15.0


async def keep_lease(
    extend: Callable[[], Awaitable[bool]], lease_seconds: float, info: dict[str, object]
) -> None:
    """Renew the lease every third of its length until `extend` says it belongs to someone else.

    No failure ends the renewal. A database error is retried after a second. While the job holds
    the lock on its own row (`hold_lease`), the renewal waits for it until the statement limit and
    is then repeated at once, so it is normally first in line when the job commits. A call is also
    limited here, because a database that went silent never reports an error.
    """
    interval = max(lease_seconds / 3, 0.05)
    limit = min(max(interval, MIN_CALL_SECONDS), MAX_CALL_SECONDS)
    loop = asyncio.get_running_loop()
    pause, failing = interval, False
    while True:
        await asyncio.sleep(pause)
        started = loop.time()
        try:
            async with asyncio.timeout(limit):
                owned = await extend()
        except Exception as error:  # the type is enough: driver messages name host and user
            if not failing:
                logger.warning(
                    "Job lease not renewed, retrying",
                    extra={**info, "error": type(error).__name__},
                )
            failing = True
            pause = max(min(RETRY_SECONDS, interval) - (loop.time() - started), 0.0)
            continue
        if not owned:
            logger.warning("Job lease no longer held, renewal ends", extra=info)
            return
        if failing:
            logger.info("Job lease renewed again", extra=info)
        pause, failing = interval, False


async def beat_while_busy(
    beat: Callable[[], None], lease_seconds: float, max_job_seconds: float, info: dict[str, object]
) -> None:
    """Beat while a job runs, but not for longer than any real job takes.

    A process whose event loop is blocked stops beating by itself. A handler that waits forever
    does not block the loop, so the time limit is what tells it from a long job.
    """
    interval = min(max(lease_seconds / 3, 0.05), MAX_BEAT_SECONDS)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max_job_seconds
    while loop.time() < deadline:
        beat()
        await asyncio.sleep(interval)
    logger.error("Job runs too long, the worker counts as hung", extra=info)


class LoopTurns:
    """When each loop of the worker last went round, whatever the outcome of the turn.

    Reports the time of the slowest loop: one stuck loop makes the whole worker look old.
    """

    def __init__(
        self,
        report: Callable[[float], None],
        loops: Sequence[str],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._report = report
        self._clock = clock
        self._last = dict.fromkeys(loops, clock())

    def turn(self, loop: str) -> None:
        self._last[loop] = self._clock()
        self._report(min(self._last.values()))


@asynccontextmanager
async def running_beside(*work: Awaitable[None]) -> AsyncIterator[None]:
    """Run the given coroutines during the block; their end or failure never affects the job."""
    tasks = [asyncio.ensure_future(one) for one in work]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
