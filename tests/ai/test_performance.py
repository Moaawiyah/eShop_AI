"""NFR-PERF-007: mock-assistant end-to-end p95 <= 1 s over the evaluation set.

Measured from the HTTP request to the response through the in-process ASGI client (session
and CSRF setup excluded), on the same requests the evaluation suite sends.
"""

from __future__ import annotations

import pytest

from ai_checks import LeakContext
from ai_data import load_eval_queries
from ai_eval import run_query
from ai_harness import assistant_session
from ai_report import P95_LIMIT_SECONDS, REPORT, percentile
from ai_truth import Truth
from app.core.settings import Settings

pytestmark = pytest.mark.anyio


async def test_p95_end_to_end_latency_is_within_one_second(
    truth: Truth, database_settings: Settings, live_redis: None, leak_ctx: LeakContext
) -> None:
    queries = load_eval_queries()
    expected_turns = sum(len(q.turns) for q in queries)
    if len(REPORT.latencies) < expected_turns:  # run alone: take the samples here
        for query in queries:
            async with assistant_session(database_settings) as session:
                await run_query(session, query, truth, leak_ctx)
    samples = REPORT.latencies[-expected_turns:]
    p95 = percentile(samples, 0.95)
    stats = REPORT.latency_stats()
    assert len(samples) >= 30
    assert p95 <= P95_LIMIT_SECONDS, f"p95 {p95:.3f}s over the evaluation set; {stats}"
