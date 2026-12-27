"""Content-free AI telemetry (SHOP-070, NFR-AI-004, ADR-0022 decision on telemetry).

One `ai_turn` event per assistant turn: counts, latencies, provider metadata, outcome and an
estimated cost. Never prompts, replies, user text, product text, customer data, IP addresses,
session IDs or credentials: the event type has no field for them and the log sink drops every
key outside `ALLOWED_FIELDS`. `MetricsTelemetry` counts the same events (SHOP-088).

Field names avoid the log redaction markers (`token`, `session`, `hash`): the JSON logger would
replace such values, so tokens are `usage_*` and the conversation is a `conversation_ref`.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from app.core.context import get_request_id
from app.core.telemetry import metrics
from app.core.telemetry.catalog import (
    ASSISTANT_DURATION,
    ASSISTANT_FALLBACKS,
    ASSISTANT_TURNS,
)
from app.modules.ai.service import TurnMeta, TurnObserver
from app.platform.gatekeeper.budget import is_mock_provider

logger = logging.getLogger(__name__)
telemetry_logger = logging.getLogger("app.ai.telemetry")

EVENT = "ai_turn"
REF_LENGTH = 16
MAX_LABEL = 64
CostFunction = Callable[[int, int], int]  # (input tokens, output tokens) -> integer cents
ALLOWED_FIELDS = frozenset(
    {
        "provider", "model", "mode", "outcome", "intent", "fallback_reason", "error_class",
        "tool_calls", "llm_calls", "usage_in", "usage_out", "usage_cache_write",
        "usage_cache_read", "latency_ms", "provider_latency_ms", "cost_cents",
        "conversation_ref", "streamed",
    }
)  # fmt: skip
_OUTCOMES = {"assistant": "ok", "refusal": "refused", "no_match": "no_match"}
_LABEL = re.compile(r"[^A-Za-z0-9_.:-]")


@dataclass(frozen=True, slots=True)
class AiTurnEvent:
    provider: str
    model: str
    mode: str
    outcome: str  # ok | refused | no_match | fallback | cancelled | error
    intent: str | None
    fallback_reason: str | None
    error_class: str | None
    tool_calls: int
    llm_calls: int
    usage_in: int
    usage_out: int
    usage_cache_write: int
    usage_cache_read: int
    latency_ms: int
    provider_latency_ms: int
    cost_cents: int
    conversation_ref: str
    streamed: bool  # answered over SSE (SHOP-071)
    correlation_id: str | None  # the log line carries it from the request context

    def log_fields(self) -> dict[str, Any]:
        """Only allow-listed fields (the allow-list is the enforcement, not the dataclass)."""
        return {k: v for k, v in asdict(self).items() if k in ALLOWED_FIELDS}


class AiTelemetry(Protocol):
    def record(self, event: AiTurnEvent) -> None: ...


class StructuredLogTelemetry:
    """Emits `ai_turn` through the application's JSON logger (correlation ID included)."""

    def record(self, event: AiTurnEvent) -> None:
        telemetry_logger.info(EVENT, extra=event.log_fields())


class MetricsTelemetry:
    """Counts the turns. The provider's calls, tokens and errors are counted where they happen
    (`app.integrations.llm`), because one turn can make several calls."""

    def record(self, event: AiTurnEvent) -> None:
        metrics.count(ASSISTANT_TURNS, outcome=event.outcome)
        metrics.observe(ASSISTANT_DURATION, event.latency_ms / 1000)
        if event.fallback_reason is not None:
            metrics.count(ASSISTANT_FALLBACKS, reason=event.fallback_reason)


class CombinedTelemetry:
    """Hands each event to several sinks."""

    def __init__(self, *sinks: AiTelemetry) -> None:
        self._sinks = sinks

    def record(self, event: AiTurnEvent) -> None:
        for sink in self._sinks:
            sink.record(event)


class InMemoryTelemetry:
    """Test sink: keeps the events."""

    def __init__(self) -> None:
        self.events: list[AiTurnEvent] = []

    def record(self, event: AiTurnEvent) -> None:
        self.events.append(event)


class ConversationRef:
    """Keyed, truncated digest of a conversation ID: correlates the turns of one conversation
    in the logs without exposing the ID (a capability for that conversation). The default key
    is random per process, so refs cannot be recomputed or linked across restarts."""

    def __init__(self, key: bytes | None = None) -> None:
        self._key = key or secrets.token_bytes(32)

    def of(self, conversation_id: str) -> str:
        if not conversation_id:
            return ""
        digest = hmac.new(self._key, conversation_id.encode(), hashlib.sha256)
        return digest.hexdigest()[:REF_LENGTH]


def label(value: str | None) -> str | None:
    """A short identifier: free text cannot enter the event through a label field."""
    return None if value is None else _LABEL.sub("_", value)[:MAX_LABEL]


def build_event(meta: TurnMeta, cost: CostFunction, refs: ConversationRef) -> AiTurnEvent:
    usage = meta.usage
    estimate = (
        0 if is_mock_provider(meta.provider) else cost(usage.input_total, usage.output_tokens)
    )
    return AiTurnEvent(
        provider=label(meta.provider) or "",
        model=label(meta.model) or "",
        mode=label(meta.mode) or "",
        outcome=meta.outcome or _OUTCOMES.get(meta.mode, "fallback"),
        intent=label(meta.intent),
        fallback_reason=label(meta.fallback_reason),
        error_class=label(meta.error_class),
        tool_calls=meta.tool_calls,
        llm_calls=meta.llm_calls,
        usage_in=usage.input_tokens,
        usage_out=usage.output_tokens,
        usage_cache_write=usage.cache_creation_input_tokens,
        usage_cache_read=usage.cache_read_input_tokens,
        latency_ms=meta.latency_ms,
        provider_latency_ms=meta.provider_ms,
        cost_cents=estimate,
        conversation_ref=refs.of(meta.conversation_id),
        streamed=meta.streamed,
        correlation_id=get_request_id(),
    )


def turn_observer(
    telemetry: AiTelemetry, cost: CostFunction, refs: ConversationRef | None = None
) -> TurnObserver:
    """The callable for `app.state.assistant_observer`; its failures never reach the turn."""
    refs = refs or ConversationRef()

    def observe(meta: TurnMeta) -> None:
        try:
            telemetry.record(build_event(meta, cost, refs))
        except Exception as error:
            logger.warning("AI telemetry failed (%s)", type(error).__name__)

    return observe
