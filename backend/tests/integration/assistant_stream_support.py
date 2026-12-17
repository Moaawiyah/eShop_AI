"""Helpers for streamed assistant tests: an SSE parser and a raw ASGI driver whose client can
disconnect at a chosen moment (httpx's ASGI transport always reads the whole body)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, MutableMapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI

from tests.integration.auth_support import CsrfClient

STREAM = "/api/v1/assistant/messages/stream"
CSRF = "/api/v1/auth/csrf"


@dataclass
class Sse:
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.events]

    def data(self, name: str) -> list[dict[str, Any]]:
        return [data for event, data in self.events if event == name]

    @property
    def text(self) -> str:
        return "".join(d["text"] for d in self.data("message"))

    @property
    def stages(self) -> list[str]:
        return [d["stage"] for d in self.data("status")]


def parse_sse(body: bytes | str) -> Sse:
    """Strict parser: every block is `event:` + one `data:` line, or a `:` comment."""
    raw = body.decode() if isinstance(body, bytes) else body
    parsed = Sse()
    for block in filter(None, raw.split("\n\n")):
        lines = block.split("\n")
        if lines[0].startswith(":"):
            assert len(lines) == 1
            parsed.comments.append(lines[0])
            continue
        assert len(lines) == 2, block
        assert lines[0].startswith("event: ")
        assert lines[1].startswith("data: ")
        parsed.events.append((lines[0][7:], json.loads(lines[1][6:])))
    return parsed


async def stream(client: CsrfClient, message: str, conversation_id: str | None = None) -> Any:
    body: dict[str, Any] = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return await client.post(STREAM, json=body)


class LiveStream:
    """One streamed request driven over raw ASGI; `disconnect()` makes the client leave."""

    def __init__(self) -> None:
        self.messages: list[MutableMapping[str, Any]] = []
        self.body = b""
        self._gone = asyncio.Event()
        self._sent = False
        self.task: asyncio.Task[None] | None = None

    async def receive(self) -> MutableMapping[str, Any]:
        if not self._sent:
            self._sent = True
            return {"type": "http.request", "body": self.payload, "more_body": False}
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def send(self, message: MutableMapping[str, Any]) -> None:
        self.messages.append(message)
        if message["type"] == "http.response.body":
            self.body += message.get("body", b"")

    @property
    def status(self) -> int:
        start = next(m for m in self.messages if m["type"] == "http.response.start")
        return int(start["status"])

    @property
    def parsed(self) -> Sse:
        return parse_sse(self.body)

    @property
    def finished(self) -> bool:
        return self.task is not None and self.task.done()

    def disconnect(self) -> None:
        self._gone.set()

    async def until(self, name: str, seconds: float = 10) -> None:
        """Wait until an event called `name` has been received."""
        async with asyncio.timeout(seconds):
            while name not in self.parsed_names():  # noqa: ASYNC110 - polls another task's state
                await asyncio.sleep(0.01)

    def parsed_names(self) -> list[str]:
        complete = self.body.rsplit(b"\n\n", 1)[0] if b"\n\n" in self.body else b""
        return parse_sse(complete).names if complete else []

    async def wait(self, seconds: float = 10) -> None:
        assert self.task is not None
        async with asyncio.timeout(seconds):
            await self.task

    payload: bytes = b""


@asynccontextmanager
async def live_stream(
    app: FastAPI, client: CsrfClient, message: str, ip: str, conversation_id: str | None = None
) -> AsyncIterator[LiveStream]:
    """Start a streamed request (the client's session, CSRF token and address `ip`)."""
    token = (await client.get(CSRF)).json()["csrf_token"]
    cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
    live = LiveStream()
    body: dict[str, Any] = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    live.payload = json.dumps(body).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": STREAM,
        "raw_path": STREAM.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(live.payload)).encode()),
            (b"x-csrf-token", token.encode()),
            (b"cookie", cookie.encode()),
        ],
        "client": (ip, 4321),
        "server": ("test", 80),
    }
    live.task = asyncio.create_task(app(scope, live.receive, live.send))  # type: ignore[arg-type]
    try:
        yield live
    finally:
        live.disconnect()
        if not live.task.done():
            async with asyncio.timeout(10):
                await asyncio.wait({live.task})


def stream_app(base: Any, **overrides: Any) -> Any:
    """`assistant_app` with streaming on and no pacing (events arrive as fast as they are made)."""
    from tests.integration.assistant_support import assistant_app

    values: dict[str, Any] = {"feature_ai_assistant_streaming": True, "ai_stream_pacing_ms": 0}
    values.update(overrides)
    return assistant_app(base, **values)
