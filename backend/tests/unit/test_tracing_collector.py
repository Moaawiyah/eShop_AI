"""A missing, slow or broken Collector costs spans, never time, memory or a clean shutdown."""

from __future__ import annotations

import gc
import logging
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.core.telemetry import tracing
from app.platform.telemetry import build_tracer
from app.platform.telemetry.otel import CLOSE_LIMIT_SECONDS, QUEUE_SPANS

pytestmark = pytest.mark.loopback
BACKEND = Path(__file__).resolve().parents[2]
SPANS = 20_000  # ten times the queue


class Collector:
    def __init__(self, behaviour: str) -> None:
        self.received: list[tuple[str, bytes]] = []
        self.release = threading.Event()
        collector = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                collector.received.append((self.path, body))
                if behaviour == "hangs":
                    collector.release.wait(30)
                self.send_response(503 if behaviour == "refuses" else 200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args: object) -> None:
                """Quiet."""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


@contextmanager
def collector(behaviour: str) -> Iterator[Collector]:
    one = Collector(behaviour)
    threading.Thread(target=one.server.serve_forever, daemon=True).start()
    try:
        yield one
    finally:
        one.release.set()
        one.server.shutdown()
        one.server.server_close()


@contextmanager
def unreachable() -> Iterator[str]:
    """A port that refuses connections."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"


def test_a_working_collector_gets_the_spans() -> None:
    with collector("works") as one:
        tracer = build_tracer("test", one.url, 1.0)
        tracing.use(tracer)
        with tracing.root("GET /x"):
            pass
        tracer.close()
        tracing.use(None)
        assert [path for path, _ in one.received] == ["/v1/traces"]


@contextmanager
def without_old_objects() -> Iterator[None]:
    """Keep what earlier tests left behind out of the garbage collection. A full collection of
    the 800,000 objects of a whole unit run stops the loop for up to 0.6 s, which says nothing
    about the tracer. Objects made inside are still collected."""
    gc.collect()
    gc.freeze()
    try:
        yield
    finally:
        gc.unfreeze()


def assert_harmless(url: str) -> None:
    tracer = build_tracer("test", url, 1.0)
    tracing.use(tracer)
    try:
        slowest = 0.0
        with without_old_objects():
            for _ in range(SPANS):
                started = time.perf_counter()
                with tracing.root("GET /x", method="GET"):
                    pass
                slowest = max(slowest, time.perf_counter() - started)
        processor = tracer._provider._active_span_processor._span_processors[0]
        assert len(processor._batch_processor._queue) <= QUEUE_SPANS  # type: ignore[attr-defined]
        assert slowest < 0.5
        started = time.perf_counter()
        tracer.close()
        assert time.perf_counter() - started < CLOSE_LIMIT_SECONDS + 1
    finally:
        tracing.use(None)


def test_no_collector() -> None:
    with unreachable() as url:
        assert_harmless(url)


@pytest.mark.parametrize("behaviour", ["hangs", "refuses"])
def test_a_collector_that_hangs_or_refuses(behaviour: str) -> None:
    with collector(behaviour) as one:
        assert_harmless(one.url)
        assert one.received


def test_problems_are_one_short_log_line(caplog: pytest.LogCaptureFixture) -> None:
    with unreachable() as url, caplog.at_level(logging.WARNING):
        tracer = build_tracer("test", url, 1.0)
        tracing.use(tracer)
        for _ in range(3):
            with tracing.root("GET /x"):
                pass
            tracer._provider.force_flush(4000)
        tracing.use(None)
        tracer.close()
    lines = [r for r in caplog.records if r.name == "app.platform.telemetry.otel"]
    assert [r.getMessage() for r in lines][:1] == ["Traces are not exported or incomplete"]
    assert len([r for r in lines if "not exported" in r.getMessage()]) == 1
    assert url not in caplog.text
    assert not any(r.exc_info for r in caplog.records)


PROGRAM = """
import sys, time
from app.core.telemetry import tracing
from app.platform.telemetry import build_tracer
tracer = build_tracer("test", sys.argv[1], 1.0)
tracing.use(tracer)
for _ in range(1000):
    with tracing.root("GET /x"):
        pass
time.sleep(0.5)
if sys.argv[2] == "close":
    tracer.close()
print("done", flush=True)
"""


@pytest.mark.parametrize("ending", ["close", "forgotten"])
def test_a_real_process_ends_although_the_collector_hangs(ending: str) -> None:
    with collector("hangs") as one:
        process = subprocess.Popen(  # noqa: S603 - our own interpreter and program
            [sys.executable, "-c", PROGRAM, one.url, ending], cwd=BACKEND, stdout=subprocess.PIPE
        )
        assert process.stdout is not None
        assert process.stdout.readline() == b"done\n"
        started = time.monotonic()
        assert process.wait(10) == 0
        assert time.monotonic() - started < 1
        process.stdout.close()
