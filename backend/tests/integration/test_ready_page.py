"""`/ready` on the API's metrics port (SHOP-090): what the public port answers, or that it does not.

The Watchdog asks here instead of on the public port, which only the frontend may reach.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
import uvicorn

from app import bootstrap_telemetry_api
from app.__main__ import server_config
from app.bootstrap_telemetry_api import ready_page
from app.core.settings import Settings
from app.core.telemetry import metrics
from app.main import create_app

pytestmark = [pytest.mark.anyio, pytest.mark.loopback]
Make = Callable[..., Settings]


@contextmanager
def public_port(status: int, delay: float = 0) -> Iterator[int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            time.sleep(delay)
            self.send_response(status if self.path == "/health/ready" else 404)
            self.send_header("Location", "http://192.0.2.1/")
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("answer", "delay", "expected", "word"),
    [
        (200, 0.0, HTTPStatus.OK, "ready"),
        (503, 0.0, HTTPStatus.SERVICE_UNAVAILABLE, "not_ready"),
        (302, 0.0, HTTPStatus.SERVICE_UNAVAILABLE, "not_ready"),  # not followed
        (200, 0.8, HTTPStatus.GATEWAY_TIMEOUT, "no_answer"),
    ],
)
async def test_it_repeats_the_answer_of_the_public_port(
    monkeypatch: pytest.MonkeyPatch, make_settings: Make,
    answer: int, delay: float, expected: HTTPStatus, word: str,
) -> None:  # fmt: skip
    monkeypatch.setattr(bootstrap_telemetry_api, "READY_LIMIT_SECONDS", 0.4)
    with public_port(answer, delay) as port:
        status, body = ready_page(make_settings(backend_port=port, backend_host="0.0.0.0"))()  # noqa: S104
    assert (status, json.loads(body)) == (expected, {"status": word})


async def test_a_closed_public_port(make_settings: Make, free_port: int) -> None:
    status, body = ready_page(make_settings(backend_port=free_port))()
    assert (status, json.loads(body)) == (HTTPStatus.GATEWAY_TIMEOUT, {"status": "no_answer"})


@asynccontextmanager
async def real_api(settings: Settings) -> AsyncIterator[tuple[str, asyncio.AbstractEventLoop]]:
    """The API with Uvicorn in a thread of its own; gives its metrics address and its loop."""
    app = create_app(settings)
    config = server_config(settings)
    config.app, config.factory = app, False
    server = uvicorn.Server(config)
    loops: list[asyncio.AbstractEventLoop] = []

    async def serve() -> None:
        loops.append(asyncio.get_running_loop())
        await server.serve()

    thread = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
    thread.start()
    try:
        async with asyncio.timeout(20):
            while not server.started:  # noqa: ASYNC110 - another thread
                await asyncio.sleep(0.05)
        yield f"http://127.0.0.1:{app.state.telemetry._server.port}", loops[0]
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 20)
        metrics.use(None)


@pytest.mark.usefixtures("live_redis")
async def test_a_hanging_event_loop_is_noticed(
    database_settings: Settings, free_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The metrics port still answers then, so its own word would prove nothing."""
    monkeypatch.setattr(bootstrap_telemetry_api, "READY_LIMIT_SECONDS", 1.0)
    settings = database_settings.model_copy(
        update={"metrics_enabled": True, "metrics_port": 0, "backend_port": free_port}
    )
    async with (
        real_api(settings) as (address, loop),
        httpx.AsyncClient(base_url=address, timeout=5, trust_env=False) as client,
    ):
        assert (await client.get("/ready")).status_code == 200
        loop.call_soon_threadsafe(time.sleep, 3)
        assert (await client.get("/ready")).json() == {"status": "no_answer"}
        assert (await client.get("/metrics")).status_code == 200
        await asyncio.sleep(2.5)
        assert (await client.get("/ready")).json() == {"status": "ready"}
        async with httpx.AsyncClient(trust_env=False) as public:
            assert (await public.get(f"http://127.0.0.1:{free_port}/ready")).status_code == 404
