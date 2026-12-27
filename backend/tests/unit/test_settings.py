"""Settings: safe defaults, environment overrides and rejected values."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.settings import REPOSITORY_ENV_FILE, Settings

MakeSettings = Callable[..., Settings]


def test_defaults_are_safe_for_local_development(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.app_env == "development"
    assert settings.app_debug is False
    assert settings.backend_host == "127.0.0.1"  # not reachable from other machines
    assert settings.backend_port == 8000
    assert settings.shutdown_timeout_seconds == 20


def test_environment_variables_override_defaults(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("BACKEND_PORT", "8100")
    monkeypatch.setenv("SHUTDOWN_TIMEOUT_SECONDS", "5")
    settings = make_settings()
    assert (settings.app_env, settings.backend_port, settings.shutdown_timeout_seconds) == (
        "test",
        8100,
        5,
    )


def test_env_file_is_read_and_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("APP_ENV=test\nBACKEND_PORT=8200\nFRONTEND_ONLY_KEY=x\n", encoding="utf-8")
    monkeypatch.setenv("BACKEND_PORT", "8300")
    settings = Settings(_env_file=env_file)
    assert (settings.app_env, settings.backend_port) == ("test", 8300)


def test_missing_env_file_is_allowed(tmp_path: Path) -> None:
    assert Settings(_env_file=tmp_path / "absent.env").app_env == "development"


def test_repository_env_file_is_at_the_repository_root() -> None:
    assert (REPOSITORY_ENV_FILE.parent / ".env.example").is_file()


@pytest.mark.parametrize(
    "values",
    [
        {"app_env": "local"},
        {"backend_port": 0},
        {"backend_port": 70000},
        {"shutdown_timeout_seconds": 0},
        {"shutdown_timeout_seconds": 121},
        {"app_debug": True, "app_env": "production"},
        {"app_debug": True, "app_env": "staging"},
    ],
)
def test_invalid_values_are_rejected(
    make_settings: MakeSettings, values: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_settings_are_immutable(make_settings: MakeSettings) -> None:
    settings = make_settings()
    with pytest.raises(ValidationError):
        settings.app_env = "production"  # type: ignore[misc]  # intentional write to a frozen model


@pytest.mark.parametrize(
    ("environment", "enabled"),
    [("development", True), ("test", True), ("staging", False), ("production", False)],
)
def test_api_docs_only_in_local_environments(
    make_settings: MakeSettings, environment: str, enabled: bool
) -> None:
    settings = make_settings(app_env=environment, allowed_origins=["https://shop.example"])
    assert settings.api_docs_enabled is enabled


def test_allowed_origins_default_is_the_local_frontend(make_settings: MakeSettings) -> None:
    assert make_settings().allowed_origins == ["http://localhost:3000", "http://127.0.0.1:3000"]


def test_allowed_origins_parse_comma_list(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", " http://localhost:3000/ , ,https://a.example:8443 ")
    assert make_settings().allowed_origins == ["http://localhost:3000", "https://a.example:8443"]


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "http://localhost:3000/app",
        "http://localhost:3000?x=1",
        "http://user:pw@localhost:3000",
        "localhost:3000",
        "ftp://localhost",
        "http://localhost:notaport",
    ],
)
def test_allowed_origins_reject_invalid_values(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", value)
    with pytest.raises(ValidationError):
        make_settings()


def test_allowed_origins_require_https_in_shared_environments(
    make_settings: MakeSettings,
) -> None:
    with pytest.raises(ValidationError):
        make_settings(app_env="production", allowed_origins=["http://shop.example"])
    ok = make_settings(app_env="staging", allowed_origins=["https://shop.example"])
    assert ok.allowed_origins == ["https://shop.example"]


def test_session_defaults_and_cookie_name(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert (settings.session_idle_seconds, settings.session_absolute_seconds) == (1800, 604800)
    assert (settings.session_cookie_secure, settings.session_cookie_samesite) == (False, "lax")
    assert settings.session_cookie_name == "eshop_session"
    assert make_settings(session_cookie_secure=True).session_cookie_name == "__Host-eshop_session"


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_secure_cookies_are_required_in_shared_environments(
    make_settings: MakeSettings, environment: str
) -> None:
    with pytest.raises(ValidationError):
        make_settings(
            app_env=environment,
            allowed_origins=["https://shop.example"],
            session_cookie_secure=False,
        )


@pytest.mark.parametrize(
    "values", [{"session_cookie_samesite": "none"}, {"session_idle_timeout_minutes": 0}]
)
def test_invalid_session_settings_are_rejected(
    make_settings: MakeSettings, values: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_rate_limit_defaults_match_the_approved_values(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.rate_limit_signin_per_minute == 5
    assert settings.rate_limit_signin_account_per_hour == 30
    assert settings.rate_limit_registration_per_hour == 10
    assert settings.rate_limit_search_per_minute == 60
    assert settings.rate_limit_backoff_max_seconds == 900
    assert settings.forwarded_allow_ips == "127.0.0.1"


def test_commerce_defaults(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.wishlist_max_items == 100
    assert settings.cart_max_quantity_per_item == 10
    assert (
        settings.shipping_standard_cents,
        settings.shipping_express_cents,
        settings.free_shipping_threshold_cents,
    ) == (599, 1499, 5000)


def test_trusted_proxies_accept_addresses_and_ranges(make_settings: MakeSettings) -> None:
    settings = make_settings(forwarded_allow_ips=" 172.29.0.10 , 10.0.0.0/8,::1 ")
    assert settings.forwarded_allow_ips == "172.29.0.10,10.0.0.0/8,::1"


@pytest.mark.parametrize("value", ["*", "", " , ", "not-an-ip", "10.0.0.0/99"])
def test_trusted_proxies_reject_wildcards_and_garbage(
    make_settings: MakeSettings, value: str
) -> None:
    with pytest.raises(ValidationError):
        make_settings(forwarded_allow_ips=value)


@pytest.mark.parametrize(
    "values",
    [
        {"rate_limit_signin_per_minute": 0},
        {"rate_limit_signin_account_per_hour": 0},
        {"rate_limit_registration_per_hour": 0},
        {"rate_limit_search_per_minute": -1},
        {"rate_limit_backoff_max_seconds": 10},
    ],
)
def test_invalid_rate_limits_are_rejected(
    make_settings: MakeSettings, values: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**values)


def test_job_settings_defaults_keep_external_schedules_off_and_local_cleanup_on(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings()
    assert settings.job_max_attempts == 5
    assert (settings.job_backoff_base_seconds, settings.job_backoff_cap_seconds) == (5.0, 900.0)
    assert settings.schedule_session_cleanup_enabled is True  # local data only
    assert settings.schedule_guest_cart_cleanup_enabled is True
    assert settings.guest_cart_max_age_days == 30


@pytest.mark.parametrize(
    ("name", "value"),
    [("job_max_attempts", 0), ("job_lease_seconds", 14), ("job_poll_interval_seconds", 0)],
)
def test_job_settings_reject_unsafe_values(
    make_settings: MakeSettings, name: str, value: int
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**{name: value})


SHARED = {"allowed_origins": ["https://shop.example"]}


def _shared(make_settings: MakeSettings, **values: object) -> Settings:
    return make_settings(app_env="production", **SHARED, **values)


def test_staff_mfa_is_required_in_production(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError, match="ADMIN_MFA_REQUIRED"):
        _shared(make_settings, admin_mfa_required=False)


def test_production_with_mfa_and_a_fernet_key_is_valid(make_settings: MakeSettings) -> None:
    settings = _shared(make_settings)
    assert settings.admin_mfa_required is True
    assert len(settings.mfa_keys) == 1


def test_production_mfa_without_a_key_is_rejected_without_leaking_values(
    make_settings: MakeSettings,
) -> None:
    with pytest.raises(ValidationError) as caught:
        _shared(make_settings, mfa_encryption_key="")
    assert "MFA_ENCRYPTION_KEY" in str(caught.value)


def test_production_rejects_an_invalid_mfa_key_without_printing_it(
    make_settings: MakeSettings,
) -> None:
    with pytest.raises(ValidationError) as caught:
        _shared(make_settings, mfa_encryption_key="not-a-fernet-key-value")
    assert "not-a-fernet-key-value" not in str(caught.value)


def test_staging_also_requires_staff_mfa(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError, match="ADMIN_MFA_REQUIRED"):
        make_settings(app_env="staging", admin_mfa_required=False, **SHARED)


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_environments_keep_staff_mfa_optional(
    make_settings: MakeSettings, environment: str
) -> None:
    settings = make_settings(app_env=environment, admin_mfa_required=False)
    assert settings.admin_mfa_required is False
    assert settings.log_pseudonym_key.get_secret_value() == ""


@pytest.mark.parametrize("key", ["", "too-short"])
def test_log_pseudonym_key_is_required_in_shared_environments(
    make_settings: MakeSettings, key: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        _shared(make_settings, log_pseudonym_key=key)
    assert "LOG_PSEUDONYM_KEY" in str(caught.value)
    assert key == "" or key not in str(caught.value)
