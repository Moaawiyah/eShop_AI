"""One contract for every provider behind `LlmPort` (ADR-0003, ADR-0020, AC-049).

The same assertions run against the mock path (scripted replies, no network) and against the
Anthropic adapter on a mock transport; `build` returns the port and a call counter.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from app.integrations.errors import InvalidRequest
from app.integrations.llm.errors import InvalidModelOutput
from app.integrations.llm.mock import ScriptedMockLlm
from app.integrations.llm.models import LlmMessage, LlmOutcome
from app.integrations.llm.port import LlmPort
from tests.integrations.llm.support import (
    SCOPE,
    USER,
    Reply,
    Wire,
    gatekept,
    make_provider,
    text_reply,
)

pytestmark = pytest.mark.anyio
VALID = '{"intent": "recommend", "budget_cents": 150000, "category": "laptops"}'
INVALID = '{"intent": "hack"}'
Build = Callable[..., tuple[LlmPort, Callable[[], int]]]


def build_scripted(*replies: str) -> tuple[LlmPort, Callable[[], int]]:
    provider = ScriptedMockLlm(replies)
    return gatekept(provider), lambda: len(provider.calls)


def build_adapter(*replies: str) -> tuple[LlmPort, Callable[[], int]]:
    queue = list(replies)

    def handler(request: Any) -> Any:
        return text_reply(queue.pop(0))(request)

    wire = Wire(handler)
    return gatekept(make_provider(wire)), lambda: len(wire.requests)


@pytest.fixture(params=[build_scripted, build_adapter], ids=["mock", "anthropic"])
def build(request: pytest.FixtureRequest) -> Build:
    return request.param  # type: ignore[no-any-return]


async def structured(llm: LlmPort) -> Any:
    return await llm.generate_structured(
        Reply, "system", USER, max_output_tokens=200, timeout=5, scope=SCOPE
    )


async def test_valid_output_is_returned_as_a_validated_model(build: Build) -> None:
    llm, calls = build(VALID)
    result = await structured(llm)
    assert isinstance(result.value, Reply)
    assert (result.value.intent, result.value.budget_cents) == ("recommend", 150000)
    assert result.outcome is LlmOutcome.OK
    assert result.usage.total > 0
    assert (result.provider, result.model) == (llm.provider, llm.model)
    assert calls() == 1


async def test_invalid_output_is_retried_once_then_succeeds(build: Build) -> None:
    llm, calls = build(INVALID, VALID)
    result = await structured(llm)
    assert result.outcome is LlmOutcome.RETRIED
    assert calls() == 2
    assert result.usage.total > 0


async def test_invalid_output_twice_is_rejected_after_exactly_two_calls(build: Build) -> None:
    llm, calls = build(INVALID, "not json at all")
    with pytest.raises(InvalidModelOutput) as raised:
        await structured(llm)
    assert calls() == 2
    assert "not json" not in str(raised.value)  # the reply is never echoed into errors


async def test_text_generation_returns_text_and_usage(build: Build) -> None:
    llm, _ = build("A short explanation.")
    result = await llm.generate_text("system", USER, max_output_tokens=50, timeout=5, scope=SCOPE)
    assert result.text == "A short explanation."
    assert result.usage.total > 0


@pytest.mark.parametrize(
    "messages",
    [
        (),
        (LlmMessage(role="user", content="hi"), LlmMessage(role="assistant", content="prefill")),
    ],
)
async def test_a_request_must_end_with_a_user_message_so_prefill_is_impossible(
    build: Build, messages: tuple[LlmMessage, ...]
) -> None:
    llm, calls = build(VALID)
    with pytest.raises(InvalidRequest):
        await llm.generate_text("system", messages, max_output_tokens=50, timeout=5, scope=SCOPE)
    assert calls() == 0
