"""Counts finished imports (SHOP-088). A run that will be retried is not finished."""

from __future__ import annotations

from collections.abc import Mapping

from app.core.telemetry import metrics
from app.core.telemetry.catalog import IMPORT_RATE, IMPORT_ROWS, IMPORTS_FINISHED

MIN_ROWS_FOR_RATE = 100  # the start-up time dominates smaller files
ROW_RESULTS = ("created", "updated", "skipped", "failed")


def import_finished(outcome: str, counts: Mapping[str, int], seconds: float) -> None:
    """`counts` is the summary of the run; empty when no row was read."""
    metrics.count(IMPORTS_FINISHED, outcome=outcome)
    for result in ROW_RESULTS:
        metrics.count(IMPORT_ROWS, counts.get(result, 0), result=result)
    total = counts.get("total", 0)
    if total >= MIN_ROWS_FOR_RATE and seconds > 0:
        metrics.observe(IMPORT_RATE, total / seconds)
