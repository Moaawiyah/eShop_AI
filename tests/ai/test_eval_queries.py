"""AI evaluation suite (SHOP-069): scripted shopping queries on the mock provider.

AC-040 (products exist and are active), AC-041 (prices equal the database), AC-042 (budget),
specification accuracy, comparison limits, no-match and refusal behaviour. The threshold is
100%: one violating reply fails the suite. Expectations are properties, not golden lists.
"""

from __future__ import annotations

import pytest

from ai_checks import LeakContext
from ai_data import EvalQuery, load_eval_queries
from ai_eval import run_query
from ai_harness import assistant_session
from ai_report import REPORT
from ai_truth import Truth
from app.core.settings import Settings

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("query", load_eval_queries(), ids=lambda q: q.id)
async def test_eval_query(
    query: EvalQuery,
    truth: Truth,
    database_settings: Settings,
    live_redis: None,
    leak_ctx: LeakContext,
) -> None:
    async with assistant_session(database_settings) as session:
        violations = await run_query(session, query, truth, leak_ctx)
    REPORT.add_case("evaluation", query.id, violations)
    failed = {name: found for name, found in violations.items() if found}
    assert not failed, f"{query.id} {query.title!r}: {failed}"
