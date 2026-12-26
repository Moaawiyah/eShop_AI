"""A client that goes away while its body is read is not a server error (PR 5 QA)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from starlette.types import Message, Scope

from tests.conftest import LogCapture

pytestmark = pytest.mark.anyio


async def post(app: FastAPI, path: str, messages: list[Message]) -> list[Message]:
    answered: list[Message] = []
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }

    async def receive() -> Message:
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        answered.append(message)

    await app(scope, receive, send)
    return answered


def part(body: bytes) -> Message:
    return {"type": "http.request", "body": body, "more_body": True}


def stream_route(app: FastAPI) -> None:
    async def read(request: Request) -> dict[str, int]:
        return {"size": sum([len(chunk) async for chunk in request.stream()])}

    app.add_api_route("/t/stream", read, methods=["POST"])


async def test_a_disconnect_while_a_route_streams_its_body_is_not_a_500(
    app: FastAPI, log_capture: LogCapture
) -> None:
    stream_route(app)
    answered = await post(app, "/t/stream", [part(b"abc"), {"type": "http.disconnect"}])
    assert answered[0]["status"] == 400
    assert not [r for r in log_capture.records if r["level"] == "ERROR"]
    access = [r for r in log_capture.records if r["event"] == "request completed"]
    assert [r["status_code"] for r in access] == [400]


async def test_other_failures_while_reading_stay_errors(
    app: FastAPI, log_capture: LogCapture
) -> None:
    async def broken(request: Request) -> None:
        raise RuntimeError("a real fault")

    app.add_api_route("/t/broken", broken, methods=["POST"])
    answered = await post(app, "/t/broken", [part(b"abc"), {"type": "http.disconnect"}])
    assert answered[0]["status"] == 500
    assert [r for r in log_capture.records if r["level"] == "ERROR"]
