"""Email normalization and validation."""

from __future__ import annotations

import pytest

from app.modules.users import normalize_email


def test_normalizes_case_and_whitespace() -> None:
    assert normalize_email("  Ada.Lovelace@Example.COM ") == "ada.lovelace@example.com"


@pytest.mark.parametrize(
    "value",
    ["", "no-at-sign", "a@b", "a@@b.com", "a b@c.com", "@c.com", "a@.com", f"{'x' * 250}@a.com"],
)
def test_rejects_malformed_addresses(value: str) -> None:
    with pytest.raises(ValueError, match="invalid email"):
        normalize_email(value)
