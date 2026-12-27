"""Provider calls: outcome by error type, tokens by kind, no content."""

from __future__ import annotations

import asyncio

import pytest

from app.core.telemetry import tracing
from app.core.telemetry.catalog import LLM_DURATION, LLM_OUTCOMES, LLM_REQUESTS, LLM_TOKENS
from app.integrations.errors import RateLimited, Timeout
from app.integrations.llm.models import LlmUsage
from app.integrations.llm.telemetry import _OUTCOMES, observed_call
from tests.telemetry_support import kept_spans, recorded_metrics, value


def test_a_good_call_reports_its_tokens() -> None:
    with recorded_metrics() as recorded, kept_spans() as kept:
        with tracing.root("POST /x"), observed_call("mock", "mock-1") as call:
            call.usage = LlmUsage(input_tokens=10, output_tokens=5, cache_read_input_tokens=3)
        assert value(recorded, LLM_REQUESTS, provider="mock", outcome="ok") == 1
        assert value(recorded, LLM_DURATION, "_count", provider="mock") == 1
        tokens = {
            kind: value(recorded, LLM_TOKENS, provider="mock", kind=kind)
            for kind in ("input", "output", "cache_read", "cache_write")
        }
        assert tokens == {"input": 10, "output": 5, "cache_read": 3, "cache_write": 0}
        (span,) = kept.named("llm generate")
        assert (span.attributes or {})["gen_ai.usage.output_tokens"] == 5


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (Timeout("slow", provider="mock", operation="generate"), "timeout"),
        (RateLimited("busy", provider="mock", operation="generate"), "rate_limited"),
        (asyncio.CancelledError(), "cancelled"),
        (RuntimeError("the prompt was: ada@example.com"), "error"),
    ],
)
def test_an_error_is_reported_by_its_kind_only(error: BaseException, outcome: str) -> None:
    with recorded_metrics() as recorded, kept_spans() as kept:
        with (
            tracing.root("POST /x"),
            pytest.raises(type(error)),
            observed_call("mock", "mock-1"),
        ):
            raise error
        assert value(recorded, LLM_REQUESTS, provider="mock", outcome=outcome) == 1
        assert "example" not in kept.dump()


def test_the_outcomes_are_those_of_the_contract() -> None:
    assert {name for _, name in _OUTCOMES} | {"ok", "error"} == LLM_OUTCOMES
