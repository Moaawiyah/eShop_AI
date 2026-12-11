"""TOTP (RFC 6238 test vectors), window handling and MFA crypto helpers (SHOP-047)."""

from __future__ import annotations

import base64

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.settings import Settings
from app.modules.auth import totp
from app.modules.auth.mfa_crypto import (
    MfaNotConfiguredError,
    SecretBox,
    hash_recovery_code,
    is_recovery_code,
    new_recovery_code,
    normalize_recovery_code,
)

# RFC 6238 Appendix B (SHA-1): the ASCII key "12345678901234567890", 8-digit codes.
RFC_KEY = b"12345678901234567890"
RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize(("unix_time", "expected"), RFC_VECTORS)
def test_rfc_6238_vectors(unix_time: int, expected: str) -> None:
    assert totp.hotp(RFC_KEY, totp.step_at(unix_time), digits=8) == expected


def test_six_digit_codes_are_the_truncation_of_the_rfc_values() -> None:
    assert totp.hotp(RFC_KEY, totp.step_at(59)) == "287082"


def test_secrets_are_random_base32_of_160_bits() -> None:
    first, second = totp.new_secret(), totp.new_secret()
    assert first != second
    assert len(first) == 32
    assert len(base64.b32decode(first)) == 20


def test_the_window_accepts_one_step_of_drift_either_way_and_no_more() -> None:
    secret, now = totp.new_secret(), 1_800_000_000
    current = totp.step_at(now)
    for offset, accepted in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
        code = totp.code_at(secret, current + offset)
        assert totp.match_step(secret, code, now) == (current + offset if accepted else None)


@pytest.mark.parametrize("bad", ["", "12345", "1234567", "abcdef", "12 456", "١٢٣٤٥٦"])
def test_malformed_codes_never_match(bad: str) -> None:
    assert totp.match_step(totp.new_secret(), bad, 1_800_000_000) is None


def test_the_provisioning_uri_carries_issuer_account_and_parameters() -> None:
    uri = totp.provisioning_uri("ABCDEFGH", "ada+admin@example.com", "eShop_AI")
    assert uri.startswith("otpauth://totp/eShop_AI:ada%2Badmin%40example.com?")
    assert "secret=ABCDEFGH" in uri
    assert "issuer=eShop_AI" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


def test_secret_box_round_trips_and_never_stores_plaintext() -> None:
    box = SecretBox([Fernet.generate_key().decode()])
    secret = totp.new_secret()
    token = box.encrypt(secret)
    assert secret not in token
    assert box.decrypt(token) == secret


def test_key_rotation_new_key_encrypts_old_key_still_decrypts() -> None:
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    token = SecretBox([old]).encrypt("value")
    rotated = SecretBox([new, old])
    assert rotated.decrypt(token) == "value"
    assert SecretBox([new]).decrypt(rotated.encrypt("again")) == "again"
    with pytest.raises(MfaNotConfiguredError):
        SecretBox([new]).decrypt(token)  # the old key was dropped


def test_secret_box_refuses_to_work_without_a_key() -> None:
    box = SecretBox([])
    assert box.configured is False
    for call in (box.require, lambda: box.encrypt("x"), lambda: box.decrypt("x")):
        with pytest.raises(MfaNotConfiguredError):
            call()


def test_recovery_codes_are_random_normalised_and_hashed() -> None:
    code = new_recovery_code()
    assert len(code) == 19
    assert is_recovery_code(code)
    assert new_recovery_code() != code
    assert normalize_recovery_code(code.lower().replace("-", " ")) == code.replace("-", "")
    assert hash_recovery_code(code) == hash_recovery_code(code.lower())
    assert code.replace("-", "") not in hash_recovery_code(code)
    assert not is_recovery_code("123456")
    assert not is_recovery_code("x" * 15)


def test_settings_reject_invalid_keys_and_mfa_requirement_without_key() -> None:
    good = Fernet.generate_key().decode()
    assert Settings(_env_file=None, mfa_encryption_key=f"{good},{good}").mfa_keys == [good, good]
    with pytest.raises(ValidationError, match="Fernet"):
        Settings(_env_file=None, mfa_encryption_key="not-a-key")
    with pytest.raises(ValidationError, match="MFA_ENCRYPTION_KEY"):
        Settings(_env_file=None, admin_mfa_required=True)
    assert Settings(_env_file=None, admin_mfa_required=True, mfa_encryption_key=good)
    secure = Settings(_env_file=None, session_cookie_secure=True)
    assert secure.mfa_pending_cookie_name == "__Host-eshop_mfa_pending"
    assert Settings(_env_file=None).mfa_pending_cookie_name == "eshop_mfa_pending"
