"""TOTP (RFC 6238) with the standard library only (SHOP-047, FR-AUTH-010).

HMAC-SHA1, 6 digits, 30 second steps: the profile every authenticator app supports.
`match_step` accepts the current step and one step either side (clock drift) and returns the
matching step so the caller can reject replays (a step at or before the last accepted one).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1  # steps accepted either side of the current one
SECRET_BYTES = 20  # 160 bits, the RFC 4226 recommendation


def new_secret() -> str:
    """A random shared secret as unpadded base32 (what authenticator apps accept)."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode().rstrip("=")


def _key(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)


def hotp(key: bytes, counter: int, digits: int = DIGITS) -> str:
    """RFC 4226 HOTP value for `counter` (dynamic truncation of HMAC-SHA1)."""
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def step_at(unix_time: float) -> int:
    return int(unix_time // STEP_SECONDS)


def code_at(secret: str, step: int) -> str:
    return hotp(_key(secret), step)


def match_step(secret: str, code: str, unix_time: float) -> int | None:
    """The step within the window whose code equals `code` (constant-time compare), else None."""
    if len(code) != DIGITS or not code.isascii() or not code.isdigit():
        return None
    key, current, matched = _key(secret), step_at(unix_time), None
    for step in range(current - WINDOW, current + WINDOW + 1):
        if hmac.compare_digest(hotp(key, step), code):  # every step is compared
            matched = step
    return matched


def provisioning_uri(secret: str, account: str, issuer: str) -> str:
    """`otpauth://` URI for authenticator apps and QR codes."""
    label = f"{quote(issuer, safe='')}:{quote(account, safe='')}"
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )
