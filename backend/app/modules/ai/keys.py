"""HMAC-SHA256 key derivation for every assistant identity-derived Redis key (SHOP-082).

Session, user, address and conversation identifiers never appear in a key, and are not
recoverable from one by hashing guesses (an IPv4 address space is 2^32, so a plain SHA-256
of an address is reversible by brute force; an HMAC under a secret is not). Each key kind is a
separate domain (`kind` is part of the message), so the same identifier gives unrelated keys
for different purposes. Rotating `AI_KEY_SALT` changes every key: counters, stream slots and
conversations of the previous salt are simply no longer found (they expire by their TTL).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from functools import cache

from app.core.settings import Settings

logger = logging.getLogger(__name__)
MIN_SECRET_BYTES = 32


@cache
def _process_secret() -> bytes:
    """One random key per process, for runs where no salt is configured (tests, and local
    development with the assistant off). Counters are then per worker, which is why shared
    environments refuse to start without `AI_KEY_SALT`."""
    return secrets.token_bytes(MIN_SECRET_BYTES)


class KeyHasher:
    def __init__(self, secret: bytes) -> None:
        if len(secret) < MIN_SECRET_BYTES:
            raise ValueError("the key secret must have at least 32 bytes")
        self._secret = secret

    def __repr__(self) -> str:
        return "KeyHasher(<secret>)"

    @classmethod
    def from_settings(cls, settings: Settings) -> KeyHasher:
        configured = settings.ai_key_salt.get_secret_value()
        if configured:
            return cls(configured.encode())
        if settings.app_env != "test":
            logger.warning("AI_KEY_SALT is not set: assistant keys use a random per-process secret")
        return cls(_process_secret())

    def digest(self, kind: str, *parts: str, length: int = 32) -> str:
        """Hex digest (truncated) of `parts` in the domain `kind`. Length-prefixed parts keep
        `("a", "bc")` and `("ab", "c")` apart."""
        message = b"".join(
            len(piece).to_bytes(4, "big") + piece for piece in (p.encode() for p in (kind, *parts))
        )
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()[:length]
