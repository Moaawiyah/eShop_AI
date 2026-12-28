"""Metrics and the span of one provider call: provider, model, counts and time, never content."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.core.telemetry import metrics, tracing
from app.core.telemetry.catalog import LLM_DURATION, LLM_REQUESTS, LLM_TOKENS
from app.integrations.errors import (
    AuthenticationFailed,
    InvalidResponse,
    RateLimited,
    Timeout,
    Unavailable,
)
from app.integrations.llm.errors import GenerationRefused
from app.integrations.llm.models import LlmUsage

_OUTCOMES: tuple[tuple[type[BaseException], str], ...] = (
    (asyncio.CancelledError, "cancelled"),
    (Timeout, "timeout"),
    (RateLimited, "rate_limited"),
    (Unavailable, "unavailable"),
    (AuthenticationFailed, "authentication"),
    (GenerationRefused, "refused"),
    (InvalidResponse, "invalid_response"),
)


@dataclass(slots=True)
class Call:
    usage: LlmUsage = field(default_factory=LlmUsage)


def outcome_of(error: BaseException) -> str:
    return next((name for kind, name in _OUTCOMES if isinstance(error, kind)), "error")


@contextmanager
def observed_call(provider: str, model: str) -> Iterator[Call]:
    call, outcome, started = Call(), "ok", time.perf_counter()
    with tracing.span("llm generate", provider=provider, model=model) as span:
        try:
            yield call
        except BaseException as error:
            outcome = outcome_of(error)
            raise
        finally:
            usage = call.usage
            metrics.count(LLM_REQUESTS, provider=provider, outcome=outcome)
            metrics.observe(LLM_DURATION, time.perf_counter() - started, provider=provider)
            for kind, tokens in (
                ("input", usage.input_tokens),
                ("output", usage.output_tokens),
                ("cache_write", usage.cache_creation_input_tokens),
                ("cache_read", usage.cache_read_input_tokens),
            ):
                metrics.count(LLM_TOKENS, tokens, provider=provider, kind=kind)
            span.set(outcome=outcome, tokens_in=usage.input_total, tokens_out=usage.output_tokens)
