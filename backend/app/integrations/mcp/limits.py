"""Generic output bounds applied to every tool result before it leaves the registry."""

from __future__ import annotations

import json
from typing import Any

from app.integrations.mcp.errors import ToolOutputError
from app.integrations.mcp.sanitize import sanitize_text

MAX_STRING = 2_000
MAX_DEPTH = 8
MAX_NODES = 5_000


def clean_value(value: Any, *, depth: int = 0, counter: list[int] | None = None) -> Any:
    """Sanitize every string in a JSON-like structure; refuse over-deep or over-large ones."""
    seen = counter if counter is not None else [0]
    seen[0] += 1
    if depth > MAX_DEPTH or seen[0] > MAX_NODES:
        raise ToolOutputError
    if isinstance(value, str):
        return sanitize_text(value, MAX_STRING)
    if isinstance(value, dict):
        return {k: clean_value(v, depth=depth + 1, counter=seen) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_value(v, depth=depth + 1, counter=seen) for v in value]
    return value


def check_size(value: Any, max_bytes: int) -> None:
    if len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()) > max_bytes:
        raise ToolOutputError
