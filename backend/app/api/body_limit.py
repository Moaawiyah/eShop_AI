"""Request body limit for every endpoint (secapp-03, SECURITY section 9).

Pure ASGI. The body is read and counted here, before routing, authentication or parsing, and
then replayed to the application: a declared `Content-Length` over the limit is refused at
once, and a body without one (chunked) as soon as the count passes the limit. Routes that
stream an upload under their own, larger limit are listed by the application factory.
"""

from __future__ import annotations

from collections.abc import Collection

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import problem_response

# The frontend proxy enforces the same number (`frontend/src/app/api/v1/[...path]/body.ts`).
MAX_BODY_BYTES = 1024 * 1024


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, unlimited: Collection[tuple[str, str]]) -> None:
        self.app = app
        self.unlimited = frozenset(unlimited)  # (method, path) with their own limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or (scope["method"], scope["path"]) in self.unlimited:
            await self.app(scope, receive, send)
            return
        length = Headers(scope=scope).get("content-length", "")
        too_large = length.isdigit() and int(length) > MAX_BODY_BYTES
        # One buffer, not one object per message: a body may arrive in very many tiny pieces.
        body = bytearray()
        interrupted: Message | None = None  # a disconnect before the body ended
        while not too_large:
            message = await receive()
            if message["type"] != "http.request":
                interrupted = message
                break
            body += message.get("body", b"")
            too_large = len(body) > MAX_BODY_BYTES
            if not message.get("more_body", False):
                break
        if too_large:
            response = problem_response(
                status=413,
                title="Content Too Large",
                code="request_too_large",
                detail="The request body is too large.",
            )
            await response(scope, receive, send)
            return

        read: list[Message] = [
            {"type": "http.request", "body": bytes(body), "more_body": interrupted is not None}
        ]
        if interrupted is not None:
            read.append(interrupted)
        del body

        async def replay() -> Message:
            return read.pop(0) if read else await receive()

        await self.app(scope, replay, send)
