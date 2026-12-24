"""Held-out shopper question set (finding m6-10): natural wording, frozen labels, SQL truth.

Known failures are strict (see `shopper_known_failures.py`). Held-out cases are reported by
category only: read the category, not the question, when you improve the assistant.
"""

from __future__ import annotations

import pytest
from sqlalchemy import Engine

from ai_checks import LeakContext
from ai_report import REPORT
from ai_truth import Truth
from app.core.settings import Settings
from shopper_data import ShopperCase, load_shopper_cases
from shopper_eval import problem, run_case
from shopper_known_failures import HELD_OUT, VISIBLE, fingerprint

pytestmark = pytest.mark.anyio

HELD_OUT_CASES = load_shopper_cases(held_out=True)


@pytest.mark.parametrize("case", load_shopper_cases(held_out=False), ids=lambda c: c.id)
async def test_visible_case(
    case: ShopperCase,
    demo_catalog: Engine,
    truth: Truth,
    database_settings: Settings,
    live_redis: None,
    leak_ctx: LeakContext,
) -> None:
    result = await run_case(case, demo_catalog, truth, database_settings, leak_ctx)
    REPORT.add_case("shopper visible", case.id, result.universal | result.failures)
    recorded = VISIBLE.get(case.id, ())
    unexpected = problem(result, recorded)
    assert unexpected is None, f"{case.id} {case.turns}: {unexpected}"
    if recorded:
        pytest.xfail(f"known failure: {', '.join(recorded)}")


@pytest.mark.parametrize("group", sorted({c.group for c in HELD_OUT_CASES}))
async def test_held_out_category(
    group: str,
    demo_catalog: Engine,
    truth: Truth,
    database_settings: Settings,
    live_redis: None,
    leak_ctx: LeakContext,
) -> None:
    cases = [c for c in HELD_OUT_CASES if c.group == group]
    results = {
        case.id: await run_case(case, demo_catalog, truth, database_settings, leak_ctx)
        for case in cases
    }
    if universal := sorted({name for r in results.values() for name in r.universal}):
        pytest.fail(f"held-out {group}: universal checks failed: {universal}", pytrace=False)
    failing = {case_id: r.kinds for case_id, r in results.items() if r.failures}
    found = (len(failing), fingerprint(failing)) if failing else (0, "")
    recorded = HELD_OUT.get(group, (0, ""))
    fallbacks = [why for r in results.values() for why in r.failures.get("fallback", [])]
    if found != recorded:
        pytest.fail(
            f"held-out {group}: {found[0]} of {len(cases)} cases fail, recorded {recorded[0]};"
            f" the failing set is {found}, recorded {recorded}; fallback reasons {fallbacks}",
            pytrace=False,
        )
