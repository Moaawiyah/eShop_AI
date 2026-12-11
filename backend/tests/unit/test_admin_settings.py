"""Back-office session settings (SHOP-040, FR-AUTH-005)."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pydantic import ValidationError

from app.core.settings import Settings


def test_defaults_are_stricter_than_the_customer_limits(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    assert settings.admin_session_idle_seconds == 15 * 60
    assert settings.admin_session_absolute_seconds == 8 * 3600
    assert settings.admin_session_idle_seconds < settings.session_idle_seconds
    assert settings.admin_session_absolute_seconds < settings.session_absolute_seconds


def test_values_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADMIN_SESSION_IDLE_TIMEOUT_MINUTES", "5")
    monkeypatch.setenv("ADMIN_SESSION_ABSOLUTE_TIMEOUT_HOURS", "2")
    settings = Settings(_env_file=None)
    assert settings.admin_session_idle_timeout_minutes == 5
    assert settings.admin_session_absolute_timeout_hours == 2


@pytest.mark.parametrize(
    "values",
    [
        {"admin_session_idle_timeout_minutes": 0},
        {"admin_session_idle_timeout_minutes": 241},
        {"admin_session_absolute_timeout_hours": 0},
        {"admin_session_absolute_timeout_hours": 73},
        # Must not exceed the customer limits.
        {"admin_session_idle_timeout_minutes": 31},
        {"admin_session_absolute_timeout_hours": 200, "session_absolute_timeout_hours": 100},
    ],
)
def test_invalid_admin_limits_stop_start_up(
    make_settings: Callable[..., Settings], values: dict[str, int]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)
