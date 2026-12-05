"""Security headers and Origin verification (NFR-SEC-008, SHOP-019).

Pure ASGI middleware. The Origin check here is the first, token-independent
layer; the CSRF synchronizer token (SHOP-032, `app.modules.auth.csrf`) is the second.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import problem_response
from app.api.middleware import route_label
from app.api.router import API_PREFIX
from app.core.http import UNSAFE_METHODS

DOCS_PATH = f"{API_PREFIX}/docs"
HSTS_VALUE = "max-age=31536000; includeSubDomains"

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# Swagger UI from FastAPI's default assets (development and test only): script and
# stylesheet from cdn.jsdelivr.net, favicon from fastapi.tiangolo.com. The page
# bootstraps itself with one inline script, so inline code is allowed here only.
DOCS_CSP = (
    "default-src 'none'; "
    "script-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
BASE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

logger = logging.getLogger(__name__)


class SecurityHeadersMiddleware:
    """Add the security headers to every HTTP response, errors included."""

    def __init__(self, app: ASGIApp, *, hsts: bool, docs_enabled: bool) -> None:
        self.app = app
        self.hsts = hsts
        self.docs_enabled = docs_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_docs = self.docs_enabled and scope["path"] == DOCS_PATH

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in BASE_HEADERS.items():
                    headers[name] = value
                headers["Content-Security-Policy"] = DOCS_CSP if is_docs else API_CSP
                if self.hsts:
                    headers["Strict-Transport-Security"] = HSTS_VALUE
            await send(message)

        await self.app(scope, receive, send_with_headers)


def referer_origin(referer: str) -> str | None:
    """`scheme://host[:port]` of a Referer URL; None when it has no usable origin."""
    try:
        parts = urlsplit(referer)
        _ = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def request_origin(headers: Headers) -> str | bool | None:
    """The origin to verify: `Origin`, else the `Referer`'s origin.

    Returns None when neither header is present, and False when a header is present
    but unusable (such as `Referer: junk`), which must be rejected.
    """
    origin = headers.get("origin")
    if origin is not None:
        return origin
    referer = headers.get("referer")
    if referer is None:
        return None
    return referer_origin(referer) or False


class OriginCheckMiddleware:
    """Reject unsafe requests whose `Origin` (or, without it, `Referer`) is not allowed.

    Requests with neither header pass here (non-browser clients); they still need
    the CSRF token. Safe methods are never blocked. The check runs before routing,
    so the logged route label is usually `<unmatched>`.
    """

    def __init__(self, app: ASGIApp, *, allowed_origins: Iterable[str]) -> None:
        self.app = app
        self.allowed = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in UNSAFE_METHODS:
            origin = request_origin(Headers(scope=scope))
            if origin is not None and (origin is False or origin not in self.allowed):
                logger.warning(
                    "Request origin rejected",
                    extra={"method": scope["method"], "route": route_label(scope)},
                )
                response = problem_response(
                    status=403,
                    title="Forbidden",
                    code="origin_not_allowed",
                    detail="The request origin is not allowed.",
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
