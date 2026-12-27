"""The internal metrics port: one path, no details, limited clients, never fatal."""

from __future__ import annotations

import http.client
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

from app.platform.telemetry import MetricsServer
from app.platform.telemetry.exposition import MAX_CLIENTS

pytestmark = pytest.mark.loopback


@contextmanager
def serving(exposition: Callable[[], bytes] = lambda: b"up 1\n") -> Iterator[int]:
    server = MetricsServer("127.0.0.1", 0, exposition)
    server.start()
    assert server.port
    try:
        yield server.port
    finally:
        server.stop()


def request(port: int, method: str = "GET", path: str = "/metrics") -> tuple[int, bytes, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.read(), str(response.headers)
    finally:
        connection.close()


def test_only_get_metrics_is_answered() -> None:
    with serving() as port:
        status, body, headers = request(port)
        assert (status, body) == (200, b"up 1\n")
        assert "text/plain" in headers
        assert "Python" not in headers
        assert request(port, path="/")[0] == 404
        assert request(port, path="/metrics?name=x")[0] == 404
        assert request(port, "POST")[0] == 501


def test_an_error_says_nothing_about_itself(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> bytes:
        raise RuntimeError("db-pw-hunter2")

    with serving(broken) as port, caplog.at_level(logging.WARNING):
        assert request(port)[:2] == (500, b"")
    assert "hunter2" not in caplog.text


def test_silent_clients_cannot_take_more_than_their_slots() -> None:
    with serving() as port:
        idle = [socket.create_connection(("127.0.0.1", port)) for _ in range(MAX_CLIENTS)]
        try:
            extra = socket.create_connection(("127.0.0.1", port), timeout=5)
            assert extra.recv(1) == b""  # closed at once
            extra.close()
        finally:
            for one in idle:
                one.close()


def test_clients_that_send_a_byte_at_a_time_lose_their_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every single read is quick, so only a limit for the whole connection helps."""
    monkeypatch.setattr("app.platform.telemetry.exposition.CONNECTION_LIMIT_SECONDS", 0.5)
    done = threading.Event()

    def drip(port: int) -> None:
        with socket.create_connection(("127.0.0.1", port)) as slow:
            while not done.wait(0.05):
                try:
                    slow.sendall(b"G")
                except OSError:
                    return

    with serving() as port:
        clients = [threading.Thread(target=drip, args=(port,)) for _ in range(MAX_CLIENTS)]
        for client in clients:
            client.start()
        try:
            time.sleep(1.5)
            assert request(port)[0] == 200
        finally:
            done.set()
            for client in clients:
                client.join()


def test_a_used_port_is_reported_and_does_not_stop_the_process(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with serving() as port, caplog.at_level(logging.ERROR):
        second = MetricsServer("127.0.0.1", port, lambda: b"")
        second.start()
        assert second.port is None
        second.stop()
    assert "Metrics server not started" in caplog.text
