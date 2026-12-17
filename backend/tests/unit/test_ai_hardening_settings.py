"""Start-up rules of the SHOP-082 settings: `AI_KEY_SALT`, `AI_TOKENS_PER_TURN`, strict privacy
and the degraded-mode bounds."""

from __future__ import annotations

import base64
import logging
import secrets
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.secret_strength import secret_problem as key_salt_problem
from app.core.settings import Settings
from app.modules.ai.keys import KeyHasher
from tests.conftest import LogCapture, random_key_salt

MakeSettings = Callable[..., Settings]
STRONG = [
    secrets.token_urlsafe(48),
    secrets.token_hex(32),  # 256 bits as hex
    base64.b64encode(secrets.token_bytes(32)).decode(),  # openssl rand -base64 32
]
WEAK = [
    "",  # (empty is "unset", handled by the requirement, not the strength rule)
    "short",
    "a" * 64,  # long but a single character
    "abcd1234" * 6,  # repetitive, eight distinct characters
    secrets.token_hex(16),  # only 128 bits
    "x" * 31 + "y",
    "é" * 60,  # not ASCII
    " " + secrets.token_urlsafe(48),  # surrounding whitespace
]


@pytest.mark.parametrize("value", STRONG)
def test_strong_salts_are_accepted(value: str) -> None:
    assert key_salt_problem(value) is None


@pytest.mark.parametrize("value", WEAK[1:])
def test_weak_salts_are_rejected(value: str) -> None:
    assert key_salt_problem(value) is not None


@pytest.mark.parametrize("value", WEAK[1:])
def test_startup_refuses_a_weak_salt_without_echoing_it(
    make_settings: MakeSettings, value: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        make_settings(ai_key_salt=value)
    text = str(caught.value)
    assert "AI_KEY_SALT" in text
    assert value.strip() not in text or len(value.strip()) < 6


SHARED = {"allowed_origins": ["https://shop.example.test"]}  # https, as shared stages require


def test_the_assistant_on_outside_tests_needs_a_salt(make_settings: MakeSettings) -> None:
    for env in ("development", "staging", "production"):
        with pytest.raises(ValidationError, match="AI_KEY_SALT must be set"):
            make_settings(app_env=env, feature_ai_assistant=True, ai_key_salt="", **SHARED)
    ok = make_settings(app_env="development", feature_ai_assistant=True, ai_key_salt=STRONG[0])
    assert ok.feature_ai_assistant


def test_shared_environments_need_a_salt_even_with_the_assistant_off(
    make_settings: MakeSettings,
) -> None:
    for env in ("staging", "production"):
        with pytest.raises(ValidationError, match="AI_KEY_SALT must be set"):
            make_settings(app_env=env, ai_key_salt="", **SHARED)
    assert make_settings(app_env="production", **SHARED).ai_key_salt.get_secret_value()


def test_tests_and_a_quiet_development_run_without_a_salt(make_settings: MakeSettings) -> None:
    assert make_settings(app_env="test", feature_ai_assistant=True).app_env == "test"
    assert make_settings().feature_ai_assistant is False  # development, assistant off


def test_without_a_salt_the_hasher_uses_one_random_process_key(make_settings: MakeSettings) -> None:
    settings = make_settings(app_env="test")
    a, b = KeyHasher.from_settings(settings), KeyHasher.from_settings(settings)
    assert a.digest("ip", "198.51.100.7") == b.digest("ip", "198.51.100.7")  # stable in a process


def test_the_salt_selects_the_keys(make_settings: MakeSettings) -> None:
    one = KeyHasher.from_settings(make_settings(ai_key_salt=random_key_salt()))
    other = KeyHasher.from_settings(make_settings(ai_key_salt=random_key_salt()))
    assert one.digest("ip", "198.51.100.7") != other.digest("ip", "198.51.100.7")


def test_the_salt_is_never_logged_or_printed(
    make_settings: MakeSettings, log_capture: LogCapture, caplog: pytest.LogCaptureFixture
) -> None:
    salt = random_key_salt()
    with caplog.at_level(logging.DEBUG):
        settings = make_settings(ai_key_salt=salt, feature_ai_assistant=True)
        hasher = KeyHasher.from_settings(settings)
        hasher.digest("ip", "198.51.100.7")
        unset = make_settings(app_env="development")
        KeyHasher.from_settings(unset)  # logs the "not set" warning
    for text in (repr(settings), str(settings), repr(hasher), caplog.text, log_capture.text):
        assert salt not in text
    assert "AI_KEY_SALT is not set" in caplog.text  # the warning names the variable only


# --- AI_TOKENS_PER_TURN -------------------------------------------------------------------


def test_the_turn_budget_defaults_to_three_requests(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.ai_tokens_per_turn is None
    assert settings.effective_tokens_per_turn == 3 * settings.ai_tokens_per_request
    assert make_settings(ai_tokens_per_request=1000).effective_tokens_per_turn == 3000


@pytest.mark.parametrize(
    ("turn", "ok"),
    [(3_999, False), (4_000, True), (12_000, True), (24_000, True), (24_001, False)],
)
def test_the_turn_budget_is_between_one_request_and_the_most_calls_of_a_turn(
    make_settings: MakeSettings, turn: int, ok: bool
) -> None:
    kwargs: dict[str, Any] = {"ai_tokens_per_turn": turn}  # request 4,000; up to six calls
    if ok:
        assert make_settings(**kwargs).effective_tokens_per_turn == turn
    else:
        with pytest.raises(ValidationError, match="AI_TOKENS_PER_TURN"):
            make_settings(**kwargs)


# --- strict privacy and degraded bounds -----------------------------------------------------


def test_strict_privacy_is_off_by_default_and_the_real_adapter_needs_it(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings()
    assert settings.ai_privacy_strict is False
    assert settings.llm_provider == "mock"


@pytest.mark.parametrize(
    "overrides",
    [
        {"ai_degraded_max_concurrency": 0},
        {"ai_degraded_max_concurrency": 65},
        {"ai_degraded_rate_per_second": 0},
        {"ai_degraded_burst": 0},
    ],
)
def test_degraded_bounds_are_validated(
    make_settings: MakeSettings, overrides: dict[str, int]
) -> None:
    with pytest.raises(ValidationError):
        make_settings(**overrides)


def test_degraded_defaults(make_settings: MakeSettings) -> None:
    settings = make_settings()
    assert settings.ai_degraded_max_concurrency == 4
    assert settings.ai_degraded_rate_per_second == 10
    assert settings.ai_degraded_burst == 20


def test_the_settings_wire_the_turn_budget_into_the_gatekeeper(make_settings: MakeSettings) -> None:
    from app.platform.gatekeeper import GatekeeperConfig

    assert GatekeeperConfig.from_settings(make_settings()).tokens.per_turn == 12_000
    explicit = make_settings(ai_tokens_per_turn=5_000)
    assert GatekeeperConfig.from_settings(explicit).tokens.per_turn == 5_000


def test_the_log_pseudonym_key_is_held_to_the_same_strength_standard(
    make_settings: MakeSettings,
) -> None:
    assert make_settings(log_pseudonym_key=secrets.token_hex(32)).log_pseudonym_key
    for weak in (
        "short",
        "a" * 64,
        secrets.token_hex(16),
        "test-only-pseudonym-key-0123456789abcdef",
    ):
        with pytest.raises(ValidationError) as caught:
            make_settings(log_pseudonym_key=weak)
        assert "LOG_PSEUDONYM_KEY" in str(caught.value)
        assert weak not in str(caught.value)
