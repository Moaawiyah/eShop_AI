"""Runs one shopper case through the HTTP API (plain mock provider) and judges the last reply."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any
from unittest.mock import patch

from sqlalchemy import Engine

from ai_checks import LeakContext
from ai_eval import universal
from ai_harness import assistant_session
from ai_report import REPORT
from ai_truth import Truth
from app.core.logging import JsonFormatter
from app.core.settings import Settings
from app.integrations.mcp.errors import ToolTimeoutError
from app.integrations.mcp.registry import ToolRegistry
from shopper_checks import Failures, judge, outcome
from shopper_data import ShopperCase
from shopper_truth import verdicts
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


@contextmanager
def search_timeout() -> Iterator[None]:
    """The product search tool runs into its time limit; every other tool works."""
    original = ToolRegistry._run

    async def run(self: ToolRegistry, spec: Any, arguments: Any) -> Any:
        if spec.name == "search_products":
            raise ToolTimeoutError
        return await original(self, spec, arguments)

    with patch.object(ToolRegistry, "_run", run):
        yield


async def run_case(
    case: ShopperCase, engine: Engine, truth: Truth, settings: Settings, ctx: LeakContext
) -> Failures:
    label, llm, out = case.label, RecordingMock(), Failures()
    async with assistant_session(settings, llm) as session:
        with ExitStack() as stack:
            logs = stack.enter_context(captured_logs())
            if label.fault == "search_timeout":
                stack.enter_context(search_timeout())
            for turn in case.turns:
                view = await session.send(turn)
                for name, found in universal(view, truth, ctx).items():
                    if found:
                        out.setdefault(name, []).extend(found)
            previous = session.views[-2] if len(session.views) > 1 else None
            out |= judge(view, previous, label, verdicts(engine, label), truth)
            if label.fault and "timeout" not in {r.outcome.value for r in session.app.state.tool_audit.records}:  # fmt: skip
                out["search not attempted"] = ["the injected timeout was never reached"]
            if label.secret:
                before = len(llm.requests)
                later = await session.send(AFTER_SECRET)
                places = {
                    "reply": view.dump + later.dump,
                    "logs": "\n".join(logs.lines),
                    "next model request": prompt_text(llm.requests[before:]),
                }
                if leaked := [name for name, text in places.items() if label.secret in text]:
                    out["secret repeated"] = leaked
    fell_back = label.fault is None and outcome(view) == "fallback"
    REPORT.shopper.add(case.group, out, held_out=case.held_out, fallback=fell_back)
    return out
