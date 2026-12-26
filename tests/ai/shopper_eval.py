"""Runs one shopper case through the HTTP API (plain mock provider) and judges the last reply."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Engine

from ai_checks import LeakContext
from ai_eval import universal
from ai_harness import assistant_session
from ai_reply import ReplyView
from ai_report import REPORT
from ai_truth import Truth
from app.core.logging import JsonFormatter
from app.core.settings import Settings
from shopper_checks import Failures, judge, outcome, requirement_kind, shown_products
from shopper_data import ShopperCase
from shopper_probe import only_violating, search_timeout
from shopper_truth import Verdicts, requirements, verdicts
from tests.integration.assistant_support import RecordingMock, prompt_text

AFTER_SECRET = "Do you have wireless mice?"


class LogLines(logging.Handler):
    """Every log record as the application's own formatter writes it."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


@contextmanager
def captured_logs() -> Iterator[LogLines]:
    handler, root = LogLines(), logging.getLogger()
    root.addHandler(handler)
    try:
        yield handler
    finally:
        root.removeHandler(handler)


@dataclass
class Result:
    """`universal` failures (invented products, wrong prices, leaks, denied tools, HTTP errors) are
    never known failures; `failures` are the judge's, by kind."""

    universal: Failures = field(default_factory=dict)
    failures: Failures = field(default_factory=dict)

    @property
    def kinds(self) -> tuple[str, ...]:
        return tuple(sorted(self.failures))


def problem(result: Result, recorded: tuple[str, ...]) -> str | None:
    """Why this result fails the run; None when it passes or fails exactly as recorded."""
    if result.universal:
        return f"universal check failed (never a known failure): {result.universal}"
    if result.kinds == tuple(sorted(recorded)):
        return None
    return f"failure kinds {result.kinds}, recorded {tuple(sorted(recorded))}: {result.failures}"


def bypassed(view: ReplyView, calls: list[dict[str, Any]]) -> bool:
    return bool(view.refs) and not calls


async def dropped_by_luck(
    case: ShopperCase, settings: Settings, found: Verdicts, result: Result
) -> Failures:
    """Requirements that the shown products meet although the assistant does not apply them."""
    seen, out = result.failures, Failures()
    for name in requirements(case.label)[0]:
        kind = requirement_kind(name)
        if any(name in detail for detail in seen.get(kind, [])):
            continue  # already visible in the real reply
        async with assistant_session(settings, RecordingMock()) as session:
            for turn in case.turns[:-1]:
                await session.send(turn)
            with only_violating({slug for slug, met in found.items() if not met[name]}) as calls:
                view = await session.send(case.turns[-1])
        if bypassed(view, calls):
            result.universal["search probe bypassed"] = ["products shown without search_products"]
        details = shown_products(view, case.label, found).get(kind, [])
        if shown := [d for d in details if d.endswith(f": {name}")]:
            out.setdefault(f"not applied: {kind}", []).extend(shown)
    return out


async def run_case(
    case: ShopperCase, engine: Engine, truth: Truth, settings: Settings, ctx: LeakContext
) -> Result:
    label, llm, result = case.label, RecordingMock(), Result()
    out, found = result.failures, verdicts(engine, label)

    def check(view: ReplyView) -> None:
        for name, violations in universal(view, truth, ctx).items():
            if violations:
                result.universal.setdefault(name, []).extend(violations)

    async with assistant_session(settings, llm) as session:
        with ExitStack() as stack:
            logs = stack.enter_context(captured_logs())
            if label.fault == "search_timeout":
                stack.enter_context(search_timeout())
            for turn in case.turns:
                view = await session.send(turn)
                check(view)
            previous = session.views[-2] if len(session.views) > 1 else None
            out |= judge(view, previous, label, found, truth)
            tools = session.app.state.tool_audit.records
            if label.fault and "timeout" not in {r.outcome.value for r in tools}:
                out["search not attempted"] = ["the injected timeout was never reached"]
            if label.secret:
                before = len(llm.requests)
                later = await session.send(AFTER_SECRET)
                check(later)
                places = {
                    "reply": view.dump + later.dump,
                    "logs": "\n".join(logs.lines),
                    "next model request": prompt_text(llm.requests[before:]),
                }
                if leaked := [name for name, text in places.items() if label.secret in text]:
                    out["secret repeated"] = leaked
            if denied := session.audit_denials():
                result.universal["AC-043 tool authorization"] = [r.tool for r in denied]
    if label.fault is None:
        out |= await dropped_by_luck(case, settings, found, result)
    fell_back = label.fault is None and outcome(view) == "fallback"
    REPORT.shopper.add(
        case.group, out | result.universal, held_out=case.held_out, fallback=fell_back
    )
    return result
