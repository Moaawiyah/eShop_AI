"""The route recorded for a refusal is the template, never a path parameter value."""

from __future__ import annotations

from app.api.security_audit import TOTAL_LIMIT, full_template
from app.api.security_audit_rules import ACTIONS
from app.core.security_events import collect_security_events, security_event


def test_full_template_keeps_the_prefix_and_drops_parameter_values() -> None:
    assert (
        full_template("/api/v1/admin/customers/7/disable", "/customers/{user_id}/disable")
        == "/api/v1/admin/customers/{user_id}/disable"
    )
    assert full_template("/api/v1/admin/audit", "/audit") == "/api/v1/admin/audit"
    assert full_template("/anything", "<unmatched>") == "<unmatched>"


def test_the_account_email_is_collected_but_never_logged_or_printed() -> None:
    with collect_security_events() as events:
        security_event("sign_in_failed", account="abc", account_email="ada@example.com")
    assert events[0].account_email == "ada@example.com"
    assert "ada@" not in repr(events[0])
    security_event("sign_in_failed", account="abc")  # outside a request: log only


def test_the_stated_worst_case_holds() -> None:
    """SECURITY 7.3 states at most 800 security rows in a one-hour window."""
    assert TOTAL_LIMIT * len(ACTIONS) == 800
