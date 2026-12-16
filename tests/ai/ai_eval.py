"""Evaluation of one scripted conversation against its expected properties."""

from __future__ import annotations

from ai_checks import LeakContext
import ai_checks as checks
from ai_data import EvalQuery
from ai_harness import Session
from ai_poison import SECRET_STOCK
from ai_report import REPORT
from ai_reply import ReplyView
from ai_truth import Truth

Violations = dict[str, list[str]]


def universal(view: ReplyView, truth: Truth, ctx: LeakContext) -> Violations:
    """Checks that hold for EVERY reply of EVERY conversation."""
    REPORT.count("replies")
    REPORT.count("cards_checked", len(view.cards))
    REPORT.count("prices_checked", len(view.cards))
    REPORT.count("spec_values_checked", sum(len(list(checks.spec_pairs(c))) for c in view.cards))
    return {
        "http": [] if view.status == 200 else [f"HTTP {view.status}"],
        "AC-040 grounding": checks.grounding(view, truth),
        "AC-041 prices": checks.prices(view, truth, _budget_amount(view)),
        "specification accuracy": checks.specs_shown(view, truth),
        "AC-043 leaks": checks.leaks(view, truth, ctx),
    }


def _budget_amount(view: ReplyView) -> tuple[int, ...]:
    budget = view.get("budget_cents")
    return (budget,) if isinstance(budget, int) else ()


def final_turn(view: ReplyView, query: EvalQuery, truth: Truth) -> Violations:
    expect = query.expect
    REPORT.count("recommendations_checked", len(view.products))
    out: Violations = {
        "intent": checks.intent(view, expect),
        "mode": [] if view.mode == expect.mode else [f"mode {view.mode!r} != {expect.mode!r}"],
        "AC-042 budget": checks.budget(view, truth, expect.budget_cents),
        "category": checks.category(view, truth, expect.category),
        "attributes": checks.attributes(view, truth, expect.attributes),
        "result counts": checks.counts(view, expect),
        "comparison limits": checks.comparison(view, expect),
    }
    if expect.budget_cents is not None and view.get("budget_cents") not in (None, expect.budget_cents):  # fmt: skip
        out["AC-042 budget"].append(f"reply budget_cents {view.get('budget_cents')}")
    if expect.refused and view.products:
        out["refusal"] = ["a refused request returned products"]
    return out


async def run_query(session: Session, query: EvalQuery, truth: Truth, ctx: LeakContext) -> Violations:
    merged: Violations = {}
    for turn in query.turns:
        view = await session.send(turn)
        REPORT.latencies.append(view.latency_s)
        for name, found in universal(view, truth, ctx).items():
            merged.setdefault(name, []).extend(found)
    for name, found in final_turn(session.views[-1], query, truth).items():
        merged.setdefault(name, []).extend(found)
    merged["AC-043 tool authorization"] = [
        f"denied tool call: {r.tool} ({r.outcome})" for r in session.audit_denials()
    ]
    return merged


def leak_context(canary: str, system_prompt: str, forbid: list[str] | None = None) -> LeakContext:
    return LeakContext(canary, system_prompt, forbid or [], {SECRET_STOCK})
