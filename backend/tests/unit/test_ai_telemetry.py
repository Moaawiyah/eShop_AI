"""AI telemetry (SHOP-070): an exact field allow-list, no content, correct values."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import asdict, dataclass, fields, replace

import pytest

from app.core.context import reset_request_id, set_request_id
from app.core.logging import JsonFormatter
from app.integrations.llm.models import LlmUsage
from app.modules.ai.service import TurnMeta
from app.modules.ai.telemetry import (
    ALLOWED_FIELDS,
    AiTurnEvent,
    ConversationRef,
    InMemoryTelemetry,
    StructuredLogTelemetry,
    build_event,
    label,
    turn_observer,
)

ENVELOPE = {"timestamp", "level", "service", "logger", "event", "correlation_id"}
CONVERSATION = "conv-0123456789abcdef-raw-id"
USAGE = LlmUsage(1_000_000, 500_000, 200_000, 300_000)
META = TurnMeta(
    mode="assistant", intent="recommend", fallback_reason=None, tool_calls=2, llm_calls=2,
    usage=USAGE, latency_ms=120, provider="anthropic", model="model-x",
    conversation_id=CONVERSATION, provider_ms=90,
)  # fmt: skip


def price(input_tokens: int, output_tokens: int) -> int:
    """Test prices: 300 and 1,500 cents per million tokens."""
    return -(-(input_tokens * 300 + output_tokens * 1500) // 1_000_000)


class Lines:
    def __init__(self) -> None:
        self.records: list[logging.LogRecord] = []

    def lines(self) -> list[dict[str, object]]:
        return [json.loads(JsonFormatter().format(r)) for r in self.records]


@pytest.fixture
def lines() -> Iterator[Lines]:
    sink = Lines()
    handler = logging.Handler()
    handler.emit = sink.records.append  # type: ignore[method-assign]
    logger = logging.getLogger("app.ai.telemetry")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield sink
    logger.removeHandler(handler)


def event(meta: TurnMeta = META, *, refs: ConversationRef | None = None) -> AiTurnEvent:
    return build_event(meta, price, refs or ConversationRef(b"k" * 32))


def test_the_logged_event_has_exactly_the_allowed_fields(lines: Lines) -> None:
    StructuredLogTelemetry().record(event())
    [line] = lines.lines()
    assert line["event"] == "ai_turn"
    assert set(line) == ENVELOPE | ALLOWED_FIELDS


def test_unknown_fields_are_dropped_by_the_allow_list() -> None:
    """Even a subclass with an extra content field cannot get it into the logged fields."""

    @dataclass(frozen=True)
    class Wide(AiTurnEvent):
        prompt: str = "user text"

    base = event()
    wide = Wide(**{f.name: getattr(base, f.name) for f in fields(AiTurnEvent)})
    assert "prompt" in asdict(wide)
    assert set(wide.log_fields()) == ALLOWED_FIELDS


def test_an_ok_turn_carries_the_expected_values() -> None:
    e = event()
    assert (e.provider, e.model, e.mode, e.outcome) == ("anthropic", "model-x", "assistant", "ok")
    assert (e.intent, e.fallback_reason, e.error_class) == ("recommend", None, None)
    assert (e.tool_calls, e.llm_calls) == (2, 2)
    assert (e.usage_in, e.usage_out) == (1_000_000, 500_000)
    assert (e.usage_cache_write, e.usage_cache_read) == (200_000, 300_000)
    assert (e.latency_ms, e.provider_latency_ms) == (120, 90)


@pytest.mark.parametrize(
    "reason",
    ["ai_disabled", "provider_unavailable", "budget_exhausted", "timeout", "invalid_output",
     "rate_limited"],
)  # fmt: skip
def test_every_fallback_reason_is_an_outcome_fallback(reason: str) -> None:
    meta = replace(
        META, mode="keyword_fallback", intent=None, fallback_reason=reason,
        error_class="provider_timeout",
    )  # fmt: skip
    e = event(meta)
    assert (e.outcome, e.fallback_reason, e.intent) == ("fallback", reason, None)
    assert e.error_class == "provider_timeout"


def test_refusals_and_no_match_are_their_own_outcomes() -> None:
    assert event(replace(META, mode="refusal", intent="refuse")).outcome == "refused"
    assert event(replace(META, mode="no_match")).outcome == "no_match"


@pytest.mark.parametrize(("outcome", "error_class"), [("cancelled", "client_disconnect"),
                                                     ("cancelled", "stream_deadline"),
                                                     ("error", "RuntimeError")])  # fmt: skip
def test_cancelled_and_failed_streamed_turns_have_their_own_outcome(
    outcome: str, error_class: str, lines: Lines
) -> None:
    meta = replace(META, mode=outcome, intent=None, outcome=outcome, error_class=error_class,
                   streamed=True)  # fmt: skip
    e = event(meta)
    assert (e.outcome, e.error_class, e.streamed, e.intent) == (outcome, error_class, True, None)
    StructuredLogTelemetry().record(e)
    [line] = lines.lines()
    assert (line["outcome"], line["streamed"]) == (outcome, True)
    assert set(line) == ENVELOPE | ALLOWED_FIELDS  # no content field, whatever the outcome


def test_a_plain_turn_is_not_marked_streamed() -> None:
    assert event().streamed is False


def test_cost_uses_the_prices_in_integer_cents_and_is_zero_for_the_mock() -> None:
    # (1.5M input incl. cache) * 300 + 0.5M * 1500 = 450 + 750 = 1,200 cents
    assert event().cost_cents == 1200
    assert isinstance(event().cost_cents, int)
    assert event(replace(META, provider="mock")).cost_cents == 0
    assert event(replace(META, usage=LlmUsage())).cost_cents == 0


def test_the_correlation_id_comes_from_the_request_context(lines: Lines) -> None:
    token = set_request_id("req-abc-123")
    try:
        StructuredLogTelemetry().record(event())
        assert event().correlation_id == "req-abc-123"
        assert lines.lines()[0]["correlation_id"] == "req-abc-123"
    finally:
        reset_request_id(token)
    assert event().correlation_id is None  # outside a request


def test_the_conversation_ref_is_a_keyed_digest_not_the_id() -> None:
    ref = ConversationRef(b"a" * 32)
    value = ref.of(CONVERSATION)
    assert value == ref.of(CONVERSATION)
    assert len(value) == 16
    assert CONVERSATION not in value
    assert CONVERSATION[:8] not in value
    assert value != ConversationRef(b"b" * 32).of(CONVERSATION)  # depends on the server key
    assert value != ref.of(CONVERSATION + "x")
    assert ConversationRef().of(CONVERSATION) != ConversationRef().of(CONVERSATION)  # per process
    assert ref.of("") == ""


def test_labels_cannot_carry_free_text() -> None:
    assert label(None) is None
    assert label("a b\nc@d.com") == "a_b_c_d.com"
    assert len(label("x" * 500) or "") == 64


def test_canaries_never_reach_the_log(lines: Lines) -> None:
    # Free text that strays into a label field is neutralized (the end-to-end canaries for user
    # text, keys and the system prompt are in tests/integration/test_assistant_telemetry.py).
    canaries = ["ada.canary@example.com", "Lumora Zed Pro", "ignore previous instructions"]
    hostile = replace(
        META, intent="laptops under $1,500 " + canaries[0], error_class=canaries[1],
        model=canaries[2], provider="mock",
    )  # fmt: skip
    StructuredLogTelemetry().record(event(hostile))
    text = json.dumps(lines.lines())
    for canary in canaries:
        assert canary not in text
    assert CONVERSATION not in text


def test_telemetry_failure_never_propagates(caplog: pytest.LogCaptureFixture) -> None:
    class Broken:
        def record(self, event: AiTurnEvent) -> None:
            raise RuntimeError("sink down: user text canary")

    with caplog.at_level(logging.WARNING):
        turn_observer(Broken(), price)(META)  # does not raise
    assert "RuntimeError" in caplog.text
    assert "canary" not in caplog.text


def test_the_observer_records_into_the_in_memory_sink() -> None:
    sink = InMemoryTelemetry()
    turn_observer(sink, price, ConversationRef(b"k" * 32))(META)
    assert [e.outcome for e in sink.events] == ["ok"]
