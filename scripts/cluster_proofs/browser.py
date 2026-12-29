"""A visitor with a browser, and the authenticator app of a staff member."""

from __future__ import annotations

import base64
import hashlib
import hmac
import http.client
import http.cookiejar
import json
import secrets as random
import struct
import time
import urllib.error
import urllib.request
from typing import Any

from .core import Report, Target


class Browser:
    """A cookie-keeping client on the host, entering through the published port like a browser."""

    def __init__(self, target: Target) -> None:
        self.origin = target.origin
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def _request(self, method: str, path: str, body: Any, headers: dict[str, str]) -> urllib.request.Request:
        data = None if body is None else json.dumps(body).encode()
        sent = {"Origin": self.origin, "X-CSRF-Token": self.csrf, "Content-Type": "application/json"}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        return urllib.request.Request(self.origin + path, data=data, method=method, headers=sent)

    def leave(self, method: str, path: str, body: Any, **headers: str) -> None:
        """Sends the request and closes the connection a moment later without having looked at the answer."""
        request = self._request(method, path, body, headers)
        self.jar.add_cookie_header(request)
        connection = http.client.HTTPConnection(self.origin.removeprefix("http://"), timeout=5)
        try:
            connection.request(method, path, json.dumps(body).encode(), dict(request.header_items()))
            time.sleep(0.3)
        except (OSError, http.client.HTTPException):
            pass  # not even sent
        finally:
            connection.close()

    def call(self, method: str, path: str, body: Any = None, **headers: str) -> tuple[int, Any, dict[str, str]]:
        request = self._request(method, path, body, headers)
        try:
            response = self._open(request)
            raw = response.read()
        except (OSError, http.client.HTTPException) as error:  # no whole answer: 0, which no check accepts
            return 0, type(error).__name__, {}
        try:
            parsed = json.loads(raw) if raw else None
        except ValueError:
            parsed = raw.decode(errors="replace")
        return response.status, parsed, {k.lower(): v for k, v in response.headers.items()}

    def _open(self, request: urllib.request.Request) -> Any:
        try:
            return self.opener.open(request, timeout=30)
        except urllib.error.HTTPError as error:
            return error

    def refresh(self) -> dict[str, str]:
        """A new CSRF token. Without one, the next request is refused, so an outage here can't look like a success."""
        _, payload, headers = self.call("GET", "/api/v1/auth/csrf")
        self.csrf = payload.get("csrf_token", "") if isinstance(payload, dict) else ""
        return headers


class Connection:
    """Keeps its connection to the storefront until the server ends it, as browsers do. It repeats nothing: a request
    that meets a connection which is just being closed fails here, while `urllib` opens a new one each time."""

    def __init__(self, origin: str) -> None:
        self.http = http.client.HTTPConnection(origin.removeprefix("http://"), timeout=30)
        self.last: http.client.HTTPResponse | None = None

    def send(self, method: str, path: str, body: bytes | None, headers: dict[str, str]) -> http.client.HTTPResponse:
        """The caller reads the answer. If that broke off, the next request starts on a new connection."""
        if self.last and not self.last.isclosed():
            self.http.close()
        try:
            self.http.request(method, path, body, headers)
            self.last = self.http.getresponse()
            return self.last
        except (OSError, http.client.HTTPException):
            self.http.close()
            raise


class KeptBrowser(Browser):
    def __init__(self, target: Target) -> None:
        super().__init__(target)
        self.connection = Connection(target.origin)

    def _open(self, request: urllib.request.Request) -> Any:
        self.jar.add_cookie_header(request)
        body = request.data if isinstance(request.data, bytes) else None
        response = self.connection.send(request.get_method(), request.selector, body, dict(request.header_items()))
        self.jar.extract_cookies(response, request)
        return response


class Customer:
    def __init__(self, target: Target, report: Report, browser: Browser | None = None) -> None:
        self.browser, self.password = browser or Browser(target), f"proof {random.token_hex(16)} pass"
        report.private.add(self.password)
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
