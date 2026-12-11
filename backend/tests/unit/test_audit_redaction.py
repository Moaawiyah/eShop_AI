"""Audit change redaction and role/permission rules (SHOP-040, SHOP-041; AC-020)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, parse_role, permissions_for
from app.core.redaction import REDACTED, is_sensitive
from app.platform.audit.redaction import redact_changes

SECRETS = [
    "password",
    "new_password",
    "password_hash",
    "session_token",
    "csrf_token",
    "totp_secret",
    "recovery_codes",
    "api_key",
    "client_secret",
    "private_key",
    "credentials",
]


@pytest.mark.parametrize("field", SECRETS)
def test_secret_fields_are_masked_but_the_change_is_still_visible(field: str) -> None:
    result = redact_changes({field: {"before": "old-secret-value", "after": "new-secret-value"}})
    assert result == {field: {"before": REDACTED, "after": REDACTED}}


def test_ordinary_fields_keep_before_and_after() -> None:
    changes = {"price_cents": {"before": 100, "after": 120}, "name": {"before": "a", "after": "b"}}
    assert redact_changes(changes) == changes


def test_secrets_nested_inside_values_are_masked() -> None:
    result = redact_changes(
        {"profile": {"before": {"name": "a", "api_key": "k1"}, "after": [{"session_id": "s"}]}}
    )
    assert result == {
        "profile": {
            "before": {"name": "a", "api_key": REDACTED},
            "after": [{"session_id": REDACTED}],
        }
    }


def test_values_become_json_compatible() -> None:
    when = datetime(2026, 12, 11, tzinfo=UTC)
    result = redact_changes(
        {"x": {"before": None, "after": {"when": when, "amount": Decimal("1.5")}}}
    )
    assert result["x"]["after"]["when"].startswith("2026-12-11")
    assert result["x"]["before"] is None


def test_none_and_empty_changes_are_empty() -> None:
    assert redact_changes(None) == {}
    assert redact_changes({}) == {}


def test_a_malformed_change_is_rejected() -> None:
    with pytest.raises(ValueError, match="before"):
        redact_changes({"name": {"old": "a", "new": "b"}})


def test_hash_totp_and_recovery_markers_are_sensitive_in_logs_too() -> None:
    assert all(is_sensitive(name) for name in ("password_hash", "totp_seed", "recovery_codes"))
    assert not is_sensitive("display_name")


def test_administrator_holds_every_permission_and_customers_none() -> None:
    assert permissions_for([Role.ADMINISTRATOR]) == frozenset(Permission)
    assert permissions_for([]) == frozenset()
    assert set(ROLE_PERMISSIONS) == set(Role)


def test_parse_role_accepts_only_known_roles() -> None:
    assert parse_role("administrator") is Role.ADMINISTRATOR
    for value in ("catalog_manager", "order_manager", "devops_operator"):
        assert parse_role(value) is Role(value)
    for value in ("customer", "Administrator", "", "catalog-manager"):
        assert parse_role(value) is None
