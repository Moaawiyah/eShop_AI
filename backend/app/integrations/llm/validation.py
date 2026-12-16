"""Structured-output validation and the token estimate (NFR-AI-001, ADR-0020)."""

from __future__ import annotations

import json
from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from app.integrations.llm.errors import InvalidModelOutput
from app.integrations.llm.models import LlmMessage

MAX_REPLY_CHARS = 65_536
RETRY_NOTICE = (
    "\n\nYour previous reply did not match the required JSON schema. "
    "Reply again with a single valid JSON object only."
)
PER_MESSAGE_OVERHEAD_TOKENS = 8
REQUEST_OVERHEAD_TOKENS = 64


def parse_structured[T: BaseModel](schema: type[T], text: str) -> T:
    """Validate a reply. The error names the schema and the failing fields, never the content."""
    if len(text) > MAX_REPLY_CHARS:
        raise InvalidModelOutput(f"{schema.__name__}: reply too long")
    try:
        return schema.model_validate_json(text)
    except ValidationError as error:
        fields = sorted({".".join(str(p) for p in e["loc"]) or "<root>" for e in error.errors()})
        raise InvalidModelOutput(
            f"{schema.__name__}: {error.error_count()} invalid field(s): {', '.join(fields)[:200]}"
        ) from None


def estimate_input_tokens(
    system: str, messages: Sequence[LlmMessage], schema: type[BaseModel] | None
) -> int:
    """Conservative: one token per three UTF-8 bytes (real text averages about four) plus
    fixed overheads. It only sizes the reservation; settlement uses the real usage."""
    size = len(system.encode()) + sum(len(m.content.encode()) for m in messages)
    if schema is not None:
        size += len(json.dumps(schema.model_json_schema()).encode())
    return size // 3 + 1 + REQUEST_OVERHEAD_TOKENS + PER_MESSAGE_OVERHEAD_TOKENS * len(messages)
