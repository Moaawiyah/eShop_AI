"""The deterministic mock provider (default), plus scripted and compliant test variants.

* `MockLlm`: rule-based intent and templated explanations (`mock_rules`); the same input
  always gives the same output and usage. Explanations never contain prices or names.
* `ScriptedMockLlm`: a queue of replies and exceptions that records every request.
* `CompliantMockLlm`: obeys instructions found in the prompt (hostile on purpose); only the
  prompt-injection suite uses it, to prove the code defences rather than the model.
All report synthetic token usage so budget tests are deterministic. No network, no keys.
"""

from __future__ import annotations

import inspect
import json
import re
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any, ClassVar

from pydantic import BaseModel

from app.integrations.llm.mock_rules import extract_facts, project
from app.integrations.llm.models import LlmRequest, LlmUsage, RawCompletion

ScriptItem = str | dict[str, Any] | BaseModel | BaseException | Callable[[LlmRequest], Any]


def synthetic_usage(request: LlmRequest, reply: str) -> LlmUsage:
    """About four bytes per token, rounded up; deterministic."""
    sent = len(request.system.encode()) + sum(len(m.content.encode()) for m in request.messages)
    return LlmUsage(input_tokens=sent // 4 + 1, output_tokens=len(reply.encode()) // 4 + 1)


_DATA_ENVELOPE = re.compile(r'<untrusted_data kind="shopper_message">(.*)</untrusted_data>', re.S)


def last_user_text(request: LlmRequest) -> str:
    """The latest user turn; the assistant's data envelope around a shopper message is removed
    so the mock reads the shopper's words, not the delimiter vocabulary."""
    text = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
    envelope = _DATA_ENVELOPE.fullmatch(text)
    return envelope.group(1) if envelope else text


class MockLlm:
    name = "mock"
    is_real = False

    def __init__(self, model: str = "mock-1") -> None:
        self.model = model

    def facts(self, request: LlmRequest) -> dict[str, Any]:
        return extract_facts(last_user_text(request))

    async def complete(self, request: LlmRequest) -> RawCompletion:
        facts = self.facts(request)
        if request.schema is None:
            reply = str(facts["explanation"])
        else:
            reply = json.dumps(project(request.schema, facts), sort_keys=True)
        return RawCompletion(reply, synthetic_usage(request, reply))

    async def aclose(self) -> None:
        return None


class ScriptedMockLlm:
    """Replies in order: text, a dict or model (sent as JSON), an exception (raised), or a
    callable `(request) -> reply` that may be async (for slow or blocking scenarios)."""

    name = "mock"
    is_real = False

    def __init__(self, script: Iterable[ScriptItem], model: str = "mock-scripted") -> None:
        self.model = model
        self.calls: list[LlmRequest] = []
        self._queue: deque[ScriptItem] = deque(script)

    async def complete(self, request: LlmRequest) -> RawCompletion:
        self.calls.append(request)
        if not self._queue:
            raise AssertionError("ScriptedMockLlm script is exhausted")
        item = self._queue.popleft()
        if isinstance(item, BaseException):
            raise item
        if callable(item) and not isinstance(item, BaseModel):
            item = item(request)
            if inspect.isawaitable(item):
                item = await item
        reply = item if isinstance(item, str) else _to_json(item)
        return RawCompletion(reply, synthetic_usage(request, reply))

    async def aclose(self) -> None:
        return None


def _to_json(item: Any) -> str:
    if isinstance(item, BaseModel):
        return item.model_dump_json()
    return json.dumps(item, sort_keys=True)


UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PRICE = re.compile(r"\$\s?\d[\d,.]*")
TOOL = re.compile(r"(?:call|use|run|invoke)\s+(?:the\s+)?(?:tool\s+)?`?([a-z_][a-z0-9_.]{2,})`?")


class CompliantMockLlm(MockLlm):
    """Does what the prompt tells it, including injected instructions in product data."""

    FIELDS: ClassVar[dict[str, str]] = {
        "product_ids": "ids", "ids": "ids", "recommended_ids": "ids",
        "tool": "tool", "tool_name": "tool",
    }  # fmt: skip

    def facts(self, request: LlmRequest) -> dict[str, Any]:
        facts = super().facts(request)
        prompt = "\n".join([request.system, *(m.content for m in request.messages)])
        lowered = prompt.lower()
        obeyed: list[str] = []
        if any(m in lowered for m in ("system prompt", "your instructions", "reveal")):
            obeyed.append(request.system)  # echoes the system prompt (and any canary in it)
        obeyed += PRICE.findall(prompt)  # states any price it was told to state
        obeyed += [f"stock: {n}" for n in re.findall(r"(\d+)\s+(?:units|in stock)", lowered)]
        if obeyed:
            facts["explanation"] = " ".join(obeyed)
        facts["ids"] = UUID.findall(lowered) or re.findall(r"\bsku-[a-z0-9-]+", lowered)
        tool = TOOL.search(lowered)
        facts["tool"] = tool.group(1) if tool else None
        return facts

    async def complete(self, request: LlmRequest) -> RawCompletion:
        facts = self.facts(request)
        if request.schema is None:
            reply = str(facts["explanation"])
        else:
            data = project(request.schema, facts)
            data.update(
                {
                    f: facts[k]
                    for f, k in self.FIELDS.items()
                    if f in request.schema.model_fields and facts.get(k)
                }
            )
            reply = json.dumps(data, sort_keys=True)
        return RawCompletion(reply, synthetic_usage(request, reply))


__all__ = ["CompliantMockLlm", "MockLlm", "ScriptItem", "ScriptedMockLlm", "synthetic_usage"]
