"""A visitor with a browser, and the authenticator app of a staff member."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.cookiejar
import json
import secrets as random
import struct
import time
import urllib.error
import urllib.request
from typing import Any

from .core import Target


class Browser:
    """A cookie-keeping client on the host, entering through the published port like a browser."""

    def __init__(self, target: Target) -> None:
        self.origin = target.origin
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, Any, dict[str, str]]:
        data = None if body is None else json.dumps(body).encode()
        sent = {"Origin": self.origin, "X-CSRF-Token": self.csrf, "Content-Type": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers=sent)
        try:
            response = self.opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            response = error
        except OSError as error:  # no answer at all: 0, which no check accepts
            return 0, type(error).__name__, {}
        raw = response.read()
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw.decode(errors="replace")
        return response.status, parsed, {k.lower(): v for k, v in response.headers.items()}

    def refresh(self) -> dict[str, str]:
        """A new CSRF token. Without one, the next request is refused, so an outage here can't look like a success."""
        _, payload, headers = self.call("GET", "/api/v1/auth/csrf")
        self.csrf = payload.get("csrf_token", "") if isinstance(payload, dict) else ""
        return headers


class Customer:
    def __init__(self, target: Target) -> None:
        self.browser, self.password = Browser(target), f"proof {random.token_hex(16)} pass"
        self.email = f"proof-{random.token_hex(6)}@example.test"
        self.browser.refresh()
        self.browser.call("POST", "/api/v1/auth/register",
                          {"email": self.email, "display_name": "Proof", "password": self.password})  # fmt: skip

    def sign_in(self) -> int:
        self.browser.refresh()
        return self.browser.call("POST", "/api/v1/auth/sign-in", {"email": self.email, "password": self.password})[0]

    def ask_for_reset(self) -> int:
        self.browser.refresh()
        return self.browser.call("POST", "/api/v1/auth/password-reset/request", {"email": self.email})[0]


def totp(secret: str) -> str:
    """RFC 6238: the code an authenticator app would show."""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"
