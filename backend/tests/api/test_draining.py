"""While the drain file exists, every answer ends its connection (SHOP-086).

A real Uvicorn with our configuration: whether a connection stays open is its decision.
"""

from __future__ import annotations

import asyncio
import http.client
import logging
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, Response
from pydantic import ValidationError
from starlette.responses import StreamingResponse

from app.__main__ import server_config
from app.api.draining import CHECK_SECONDS, DrainSignal
from app.core.settings import Settings
from app.main import create_app

pytestmark = pytest.mark.loopback
Make = Callable[..., Settings]
HEADERS = {"Origin": "http://localhost:3000", "X-Request-ID": "drain-test"}


def add_routes(app: FastAPI) -> None:
    @app.api_route("/test/unchanged", methods=["GET", "HEAD"])
    async def unchanged() -> Response:
        return Response(status_code=304)

    @app.get("/test/broken")
    async def broken() -> None:
        raise RuntimeError("test")

    @app.get("/test/stream")
    async def stream() -> StreamingResponse:
        async def parts() -> AsyncIterator[bytes]:
            for _ in range(5):
                yield b"data: x\n\n"
                await asyncio.sleep(0.05)

        return StreamingResponse(parts(), media_type="text/event-stream")


@contextmanager
def running(settings: Settings) -> Iterator[None]:
    app = create_app(settings)
    add_routes(app)
    config = server_config(settings)
    config.app, config.factory = app, False
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        yield
    finally:
        server.should_exit = True
        thread.join(20)


@pytest.fixture
def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def drain_file(tmp_path: Path) -> Path:
    return tmp_path / "draining"


@pytest.fixture
def client(
    make_settings: Make, drain_file: Path, free_port: int
) -> Iterator[http.client.HTTPConnection]:
    settings = make_settings(app_env="test", backend_port=free_port, drain_file=str(drain_file))
    with running(settings):
        connection = http.client.HTTPConnection("127.0.0.1", free_port, timeout=10)
        yield connection
        connection.close()


def ask(
    client: http.client.HTTPConnection, method: str, path: str
) -> tuple[int, str | None, bytes]:
    """Status, `Connection` header and body. `client.sock` is None once the server has closed."""
    client.request(method, path, headers=HEADERS)
    response = client.getresponse()
    return response.status, response.getheader("connection"), response.read()


ANSWERS = [
    ("GET", "/health/live", 200),
    ("HEAD", "/test/unchanged", 304),
    ("GET", "/test/unchanged", 304),
    ("GET", "/test/broken", 500),
    ("GET", "/test/stream", 200),
    ("GET", "/api/v1/none", 404),
    ("POST", "/api/v1/none", 404),
]


@pytest.mark.parametrize(("method", "path", "status"), ANSWERS)
def test_every_answer_ends_its_connection_while_draining(
    client: http.client.HTTPConnection, drain_file: Path, method: str, path: str, status: int
) -> None:
    before = ask(client, method, path)
    assert before[:2] == (status, None)
    assert client.sock is not None  # kept open
    drain_file.touch()
    time.sleep(CHECK_SECONDS * 1.5)

    assert ask(client, method, path) == (status, "close", before[2])  # complete, not cut
    assert client.sock is None
    # A new connection is served in the same way.
    assert ask(client, method, path) == (status, "close", before[2])
    assert ask(client, "GET", "/health/live")[0] == 200


def test_it_ends_with_the_file(client: http.client.HTTPConnection, drain_file: Path) -> None:
    drain_file.touch()
    time.sleep(CHECK_SECONDS * 1.5)
    assert ask(client, "GET", "/health/live")[1] == "close"
    drain_file.unlink()
    time.sleep(CHECK_SECONDS * 1.5)
    assert ask(client, "GET", "/health/live")[1] is None


def test_a_file_left_by_the_container_before_is_removed_at_the_start(
    make_settings: Make, drain_file: Path, free_port: int
) -> None:
    drain_file.touch()
    settings = make_settings(app_env="test", backend_port=free_port, drain_file=str(drain_file))
    with running(settings):
        assert not drain_file.exists()
        connection = http.client.HTTPConnection("127.0.0.1", free_port, timeout=10)
        assert ask(connection, "GET", "/health/live")[1] is None
        connection.close()


def test_a_path_that_cannot_be_removed_does_not_stop_the_start(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    DrainSignal(tmp_path).forget_old()
    assert "Old drain file not removed" in caplog.text
    DrainSignal(tmp_path / "missing" / "draining").forget_old()


def test_the_file_is_looked_for_rarely_and_reported_once(
    drain_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    now, looks = 100.0, 0
    exists = Path.exists

    def counted(path: Path) -> bool:
        nonlocal looks
        looks += 1
        return exists(path)

    monkeypatch.setattr(Path, "exists", counted)
    signal = DrainSignal(drain_file, clock=lambda: now)
    with caplog.at_level(logging.INFO):
        assert not any(signal.active() for _ in range(1000))
        assert looks == 1
        drain_file.touch()
        assert not signal.active()
        now += CHECK_SECONDS
        assert all(signal.active() for _ in range(1000))
        now += CHECK_SECONDS
        assert signal.active()
        assert looks == 3
    assert caplog.text.count("Draining") == 1


def test_the_reaction_is_quick_and_the_path_absolute(make_settings: Make) -> None:
    assert CHECK_SECONDS <= 0.5
    assert make_settings().drain_file == "/tmp/draining"  # noqa: S108 - the path of the chart
    with pytest.raises(ValidationError):
        make_settings(drain_file="draining")
