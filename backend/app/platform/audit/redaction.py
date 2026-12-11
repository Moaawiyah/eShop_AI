"""Redaction of audit `changes` (FR-ADM-010, AC-020): no secret value is ever stored.

`changes` has the shape `{field: {"before": ..., "after": ...}}`. A field whose name is
sensitive (`app.core.redaction`: passwords and hashes, tokens, session and CSRF values, TOTP
secrets, recovery codes, API keys, credentials) keeps its entry, so the audit trail still shows
that it changed, but both values become `[REDACTED]`. Nested mappings inside a value are
redacted by key as well. Values are converted to JSON-compatible types.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic_core import to_jsonable_python

from app.core.redaction import REDACTED, is_sensitive, redact

ChangeSet = Mapping[str, Mapping[str, Any]]


def redact_changes(changes: ChangeSet | None) -> dict[str, Any]:
    """A JSON-ready, redacted copy of `changes` (empty when None)."""
    result: dict[str, Any] = {}
    for field, change in (changes or {}).items():
        if set(change) - {"before", "after"}:
            raise ValueError("audit changes must be {field: {'before': ..., 'after': ...}}")
        if is_sensitive(field):
            result[field] = {"before": REDACTED, "after": REDACTED}
            continue
        result[field] = redact(to_jsonable_python(dict(change), fallback=str))
    return result
