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
from shopper_eval import run_case
from shopper_known_failures import HELD_OUT, VISIBLE, fingerprint

pytestmark = pytest.mark.anyio

HELD_OUT_CASES = load_shopper_cases(held_out=True)


def _param(case: ShopperCase) -> object:
    known = VISIBLE.get(case.id)
    # `raises`: a crash of the harness is an error, never a "known failure".
    marks = [pytest.mark.xfail(strict=True, raises=AssertionError, reason=known)] if known else []
    return pytest.param(case, id=case.id, marks=marks)


@pytest.mark.parametrize("case", [_param(c) for c in load_shopper_cases(held_out=False)])
async def test_visible_case(
    case: ShopperCase,
    demo_catalog: Engine,
    truth: Truth,
    database_settings: Settings,
    live_redis: None,
    leak_ctx: LeakContext,
) -> None:
    failures = await run_case(case, demo_catalog, truth, database_settings, leak_ctx)
    REPORT.add_case("shopper visible", case.id, failures)
    assert not failures, f"{case.id} {case.turns}: {failures}"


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
    failing = [
        case.id
        for case in cases
        if await run_case(case, demo_catalog, truth, database_settings, leak_ctx)
    ]
    found = (len(failing), fingerprint(failing)) if failing else (0, "")
    recorded = HELD_OUT.get(group, (0, ""))
    if found != recorded:
        pytest.fail(
            f"held-out {group}: {found[0]} of {len(cases)} cases fail, recorded {recorded[0]};"
            f" the failing set is {found}, recorded {recorded}",
            pytrace=False,
        )
