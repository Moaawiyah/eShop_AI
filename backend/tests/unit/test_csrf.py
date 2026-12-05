"""CSRF token comparison and rejection reasons (SHOP-032)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.modules.auth.csrf import csrf_rejection_reason, tokens_match
from app.modules.auth.sessions import SessionRecord

NOW = datetime(2026, 12, 5, tzinfo=UTC)


def record(token: str) -> SessionRecord:
    return SessionRecord("hash", None, None, token, NOW, NOW, NOW)


@pytest.mark.parametrize(
    ("supplied", "expected"),
    [
        ("expected-token", True),
        ("expected-tokeN", False),
        ("expected-token ", False),
        ("", False),
        (None, False),
        ("x" * 300, False),
        ("expected-töken", False),
    ],
)
def test_tokens_match(supplied: str | None, expected: bool) -> None:
    assert tokens_match(supplied, "expected-token") is expected


def test_rejection_reasons() -> None:
    assert csrf_rejection_reason("expected-token", None) == "no_session"
    assert csrf_rejection_reason(None, record("expected-token")) == "missing_token"
    assert csrf_rejection_reason("", record("expected-token")) == "missing_token"
    assert csrf_rejection_reason("other", record("expected-token")) == "invalid_token"
    assert csrf_rejection_reason("expected-token", record("expected-token")) is None
