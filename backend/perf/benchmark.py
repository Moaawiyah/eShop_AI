"""In-process catalog benchmark through `CatalogService` (single client, indicative only).

The PRD targets (NFR-PERF-001, NFR-PERF-002) are defined for the PE-1 load test
with 20 virtual users over HTTP (SHOP-081); these numbers are a baseline.
"""

from __future__ import annotations

import logging
import math
import os
import platform
import subprocess  # fixed `git rev-parse HEAD`, no user input
import sys
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from app.database.engine import Database
from app.modules.catalog.service import CatalogService
from perf import DATASET_VERSION
from perf.loader import row_counts
from perf.scenarios import Scenario, build_scenarios, sample_slugs

logger = logging.getLogger(__name__)
DEFAULT_WARMUP = 20
DEFAULT_ITERATIONS = 200


def percentile(sorted_values: list[float], fraction: float) -> float:
    """Nearest-rank percentile of an ascending list."""
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(samples_ms: list[float]) -> dict[str, float]:
    ordered = sorted(samples_ms)
    return {
        "min_ms": round(ordered[0], 3),
        "p50_ms": round(percentile(ordered, 0.50), 3),
        "p95_ms": round(percentile(ordered, 0.95), 3),
        "max_ms": round(ordered[-1], 3),
    }


def git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True, text=True, check=True, timeout=5,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


async def run_scenario(
    database: Database, scenario: Scenario, warmup: int, iterations: int
) -> dict[str, Any]:
    """Each iteration uses a fresh session, like one request; warm-up is not measured."""
    samples: list[float] = []
    for i in range(warmup + iterations):
        started = time.perf_counter()
        async with database.session() as session:
            await scenario.operation(CatalogService(session))
        elapsed_ms = (time.perf_counter() - started) * 1000
        if i >= warmup:
            samples.append(elapsed_ms)
    result: dict[str, Any] = {"name": scenario.name, "iterations": iterations, **summarize(samples)}
    result["target_p95_ms"] = scenario.target_ms
    result["within_target"] = (
        None if scenario.target_ms is None else (result["p95_ms"] <= scenario.target_ms)
    )
    return result


async def metadata(database: Database, seed: int, counts: dict[str, int]) -> dict[str, Any]:
    async with database.session() as session:
        version = (await session.execute(text("SHOW server_version"))).scalar_one()
    return {
        "timestamp_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "python": sys.version.split()[0],
        "postgresql": version,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "dataset_version": DATASET_VERSION,
        "seed": seed,
        "row_counts": counts,
        "note": "single-client in-process baseline; NFR-PERF targets apply to the PE-1 load test",
    }


async def run_benchmark(
    database: Database,
    seed: int,
    warmup: int = DEFAULT_WARMUP,
    iterations: int = DEFAULT_ITERATIONS,
) -> dict[str, Any]:
    """Run every scenario and return metadata plus per-scenario statistics."""
    async with database.session() as session:
        slugs = await sample_slugs(session, seed)
        counts = await row_counts(session)
    if not slugs:
        raise RuntimeError("no performance products found; load the dataset first")
    results = []
    for scenario in build_scenarios(slugs):
        results.append(await run_scenario(database, scenario, warmup, iterations))
        logger.info(format_row(results[-1]))
    return {
        "metadata": await metadata(database, seed, counts),
        "warmup": warmup,
        "results": results,
    }


def format_row(result: dict[str, Any]) -> str:
    target = result["target_p95_ms"]
    flag = "" if target is None else ("ok" if result["within_target"] else "OVER")
    return (
        f"{result['name']:<26} min {result['min_ms']:>8.2f}  p50 {result['p50_ms']:>8.2f}  "
        f"p95 {result['p95_ms']:>8.2f}  max {result['max_ms']:>8.2f} ms  {flag}"
    )
