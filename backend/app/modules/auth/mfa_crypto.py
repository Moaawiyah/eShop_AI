"""Encryption of TOTP secrets at rest and recovery-code hashing (SHOP-047, SECURITY section 5).

Secrets use Fernet (AES-128-CBC with HMAC-SHA256, from `cryptography`) through `MultiFernet`:
`MFA_ENCRYPTION_KEY` may list several keys; the first encrypts and all decrypt, so rotation is
"prepend a new key, re-encrypt lazily, drop the old key later".

Recovery codes are 80 random bits, far beyond brute force, so a plain SHA-256 of the
normalised code is enough (no Argon2 or pepper needed): a leaked table cannot be inverted
and, unlike a password, the input is never a human-chosen low-entropy string.
"""

from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.errors import AppError

RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_BYTES = 10  # 80 bits -> 16 base32 characters


class MfaNotConfiguredError(AppError):
    status_code = 503
    code = "mfa_not_configured"
    title = "Multi-factor authentication is not configured"

    def __init__(self) -> None:
        super().__init__("Multi-factor authentication is not available on this server.")


class SecretBox:
    """Encrypts and decrypts short secrets; refuses to work without a configured key."""

    def __init__(self, keys: list[str]) -> None:
        self._fernet = MultiFernet([Fernet(key) for key in keys]) if keys else None

    @property
    def configured(self) -> bool:
        return self._fernet is not None

    def require(self) -> None:
        if self._fernet is None:
            raise MfaNotConfiguredError

    def encrypt(self, plaintext: str) -> str:
        if self._fernet is None:
            raise MfaNotConfiguredError
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        if self._fernet is None:
            raise MfaNotConfiguredError
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken:  # wrong or removed key: a configuration problem, not user input
            raise MfaNotConfiguredError from None


def new_recovery_code() -> str:
    """`XXXX-XXXX-XXXX-XXXX` (base32, no ambiguous padding)."""
    raw = base64.b32encode(secrets.token_bytes(RECOVERY_CODE_BYTES)).decode()
    return "-".join(raw[i : i + 4] for i in range(0, 16, 4))


def normalize_recovery_code(value: str) -> str:
    return value.replace("-", "").replace(" ", "").upper()


def is_recovery_code(value: str) -> bool:
    normalized = normalize_recovery_code(value)
    return len(normalized) == 16 and normalized.isalnum() and normalized.isascii()


def hash_recovery_code(value: str) -> str:
    return hashlib.sha256(normalize_recovery_code(value).encode()).hexdigest()
