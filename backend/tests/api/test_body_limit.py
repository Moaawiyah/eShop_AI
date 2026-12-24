"""Request bodies are limited before anything parses them (secapp-03)."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx2 as httpx
import pytest
from fastapi import FastAPI, Request
from starlette.types import Message, Receive, Scope, Send

from app.api.body_limit import MAX_BODY_BYTES, BodyLimitMiddleware

pytestmark = pytest.mark.anyio
UPLOAD = "/api/v1/admin/imports/dry-runs"


def make_app() -> FastAPI:
    app = FastAPI()

    async def size(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    app.add_api_route("/echo", size, methods=["POST"])
    app.add_api_route(UPLOAD, size, methods=["POST", "PUT"])
    app.add_middleware(BodyLimitMiddleware, unlimited={("POST", UPLOAD)})
    return app


async def chunks(total: int, size: int = 65_536) -> AsyncIterator[bytes]:
    while total > 0:
        yield b"x" * min(size, total)
        total -= size


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://test")


@pytest.mark.parametrize("declared", [True, False])
async def test_a_body_over_the_limit_is_413(declared: bool) -> None:
    total = MAX_BODY_BYTES + 1
    async with client() as http:
        content = b"x" * total if declared else chunks(total)
        response = await http.post("/echo", content=content)
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "request_too_large"


@pytest.mark.parametrize("declared", [True, False])
async def test_a_body_at_the_limit_arrives_whole(declared: bool) -> None:
    async with client() as http:
        content = b"x" * MAX_BODY_BYTES if declared else chunks(MAX_BODY_BYTES)
        response = await http.post("/echo", content=content)
    assert response.json() == {"size": MAX_BODY_BYTES}


async def test_only_the_upload_route_is_exempt() -> None:
    body = b"x" * (MAX_BODY_BYTES + 1)
    async with client() as http:
        assert (await http.post(UPLOAD, content=body)).json() == {"size": len(body)}
        assert (await http.put(UPLOAD, content=body)).status_code == 413


async def test_an_endless_body_is_refused_after_the_limit_and_never_reaches_the_app() -> None:
    reads, sent, reached = 0, [], False

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal reached
        reached = True

    async def receive() -> Message:
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": b"x" * 65_536, "more_body": True}

    async def send(message: Message) -> None:
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/echo", "headers": []}
    await BodyLimitMiddleware(app, unlimited=set())(scope, receive, send)
    assert sent[0]["status"] == 413
    assert reads == MAX_BODY_BYTES // 65_536 + 1
    assert not reached


async def test_the_application_refuses_a_large_sign_in_body(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        response = await http.post("/api/v1/auth/sign-in", content=chunks(MAX_BODY_BYTES + 1))
    assert response.status_code == 413
    assert response.json()["correlation_id"] == response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"
