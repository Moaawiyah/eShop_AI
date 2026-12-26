"""The real worker entry point plus two job types for process tests (run with `python -m`).

`demo.long` runs for `seconds` and `demo.blocked` blocks the whole event loop.
"""

from __future__ import annotations

import asyncio
import functools
import sys
import time

import app.worker as worker_module
from app.platform.jobs import HeartbeatReporter, JobContext, JobRegistry

build_registry = worker_module.build_registry


async def long_job(context: JobContext) -> None:
    await asyncio.sleep(context.payload["seconds"])


async def blocked_job(context: JobContext) -> None:
    time.sleep(context.payload["seconds"])  # noqa: ASYNC251 (the point: a hung process)


def with_demo_jobs(*args: object) -> JobRegistry:
    registry = build_registry(*args)  # type: ignore[arg-type]
    registry.register("demo.long", long_job)
    registry.register("demo.blocked", blocked_job)
    return registry


if __name__ == "__main__":
    worker_module.build_registry = with_demo_jobs  # type: ignore[assignment]
    reporter = functools.partial(HeartbeatReporter, interval_seconds=0.5)  # not 15 s
    worker_module.HeartbeatReporter = reporter  # type: ignore[assignment,misc]
    sys.exit(worker_module.main([]))
