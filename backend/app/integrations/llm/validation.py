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


def estimate_text_tokens(text: str) -> int:
    """An upper-bound token estimate for one string (SHOP-082): ASCII at one token per three
    bytes (English prose averages about four characters per token; this keeps the earlier
    margin), every other UTF-8 byte as a token of its own. One token per byte is the worst case
    of byte-level BPE tokenizers, which fall back to single bytes for code points outside
    their vocabulary; published ratios stay below it (CJK about 1 to 2 tokens per character
    against 3 bytes, emoji about 2 to 4 against 4 bytes, accented Latin 1 to 2 against 2
    bytes). Settlement still uses the provider's reported usage."""
    data = text.encode(errors="surrogatepass")  # a lone surrogate counts as three bytes
    ascii_bytes = len(text.encode("ascii", "ignore"))
    return -(-ascii_bytes // 3) + (len(data) - ascii_bytes)


def estimate_input_tokens(
    system: str, messages: Sequence[LlmMessage], schema: type[BaseModel] | None
) -> int:
    """Conservative: `estimate_text_tokens` of every part plus fixed overheads. It only sizes
    the reservation; settlement uses the real usage."""
    total = estimate_text_tokens(system) + sum(estimate_text_tokens(m.content) for m in messages)
    if schema is not None:
        total += estimate_text_tokens(json.dumps(schema.model_json_schema()))
    return total + 1 + REQUEST_OVERHEAD_TOKENS + PER_MESSAGE_OVERHEAD_TOKENS * len(messages)
