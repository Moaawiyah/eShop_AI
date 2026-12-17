"""One strength standard for server-side HMAC secrets (`AI_KEY_SALT`, `LOG_PSEUDONYM_KEY`)."""

from __future__ import annotations

import re

MIN_KEY_SALT_BITS = 256  # 32 bytes of entropy
MIN_KEY_SALT_DISTINCT = 12
HEX_ONLY = re.compile(r"[0-9a-fA-F]+")


def secret_problem(value: str) -> str | None:
    """Why a secret is too weak, or None. A conservative entropy bound: 4 bits per
    character for hex, 6 for any other alphabet (base64 and base64url carry exactly 6); at
    least 256 bits are required, so `openssl rand -hex 32`, `openssl rand -base64 32` and
    `secrets.token_urlsafe(48)` pass and a short, repetitive or hex string of 16 bytes does
    not. Never includes the value."""
    if value != value.strip() or not value.isascii() or not value.isprintable():
        return "must be printable ASCII without surrounding whitespace"
    bits = len(value) * (4 if HEX_ONLY.fullmatch(value) else 6)
    if bits < MIN_KEY_SALT_BITS or len(set(value)) < MIN_KEY_SALT_DISTINCT:
        return "must carry at least 32 random bytes (for example 64 hex characters)"
    return None
