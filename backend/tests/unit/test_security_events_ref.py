"""account_ref is a keyed pseudonym: HMAC-SHA256 under LOG_PSEUDONYM_KEY (SHOP-082 L-3)."""

from __future__ import annotations

import hashlib
import secrets

import pytest

from app.core.security_events import REF_LENGTH, account_ref
from app.core.settings import get_settings

EMAIL = "shopper@example.test"


def _use_key(monkeypatch: pytest.MonkeyPatch, key: str) -> None:
    monkeypatch.setenv("LOG_PSEUDONYM_KEY", key)
    get_settings.cache_clear()


def test_same_email_same_key_gives_the_same_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_key(monkeypatch, secrets.token_hex(32))
    assert account_ref(EMAIL) == account_ref(EMAIL)
    assert account_ref(EMAIL) != account_ref("other@example.test")


def test_another_key_gives_another_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    key_a = secrets.token_hex(32)
    _use_key(monkeypatch, key_a)
    first = account_ref(EMAIL)
    _use_key(monkeypatch, secrets.token_hex(32))
    assert account_ref(EMAIL) != first


def test_ref_keeps_its_length_and_hides_the_email(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_key(monkeypatch, secrets.token_hex(32))
    ref = account_ref(EMAIL)
    assert len(ref) == REF_LENGTH == 12
    assert "shopper" not in ref
    assert EMAIL not in ref


def test_ref_is_not_the_unkeyed_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_key(monkeypatch, secrets.token_hex(32))
    assert account_ref(EMAIL) != hashlib.sha256(EMAIL.encode()).hexdigest()[:REF_LENGTH]


def test_unset_key_falls_back_to_a_stable_per_process_key() -> None:
    assert account_ref(EMAIL) == account_ref(EMAIL)
    assert len(account_ref(EMAIL)) == REF_LENGTH
