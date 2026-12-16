"""Threaded loopback HTTP server with selectable failure scenarios.

Image scenarios (SHOP-062) are under `/img/<scenario>`, see `fixture_server.images`.
Paths: `/v1/products` and `/v1/prices` (optional `?cursor=`), optionally prefixed with
`/s/<scenario>` to inject a failure. `/_stats` returns request counts per scenario and
`/_reset` clears them. Counters make "once" scenarios and the deterministic `flaky` cycle
reproducible. The server only binds to 127.0.0.1.
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fixture_server.dataset import page
from fixture_server.images import body_for, png

LOOPBACK = "127.0.0.1"
OVERSIZED_BYTES = 1_500_000
JSON = "application/json"


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def log_message(self, format: str, *args: Any) -> None:
        return None

    def _send(self, status: int, body: bytes, ctype: str = JSON, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        if parts.path == "/_stats":
            return self._send(200, json.dumps(dict(self.server.counts)).encode())
        if parts.path == "/_reset":
            self.server.counts.clear()
            return self._send(200, b"{}")
        if parts.path.startswith("/img/"):
            return self._image(parts.path.removeprefix("/img/").strip("/"))
        scenario, path = "ok", parts.path
        if path.startswith("/s/"):
            scenario, _, path = path.removeprefix("/s/").partition("/")
        rest = path.lstrip("/")
        kind = rest.removeprefix("v1/")
        if kind not in ("products", "prices"):
            return self._send(404, b'{"error":"not_found"}')
        count = self.server.hit(scenario)
        cursor = (parse_qs(parts.query).get("cursor") or [""])[0] or None
        return self._scenario(scenario, count, kind, cursor)

    def _image(self, scenario: str) -> None:
        self.server.hit(f"img/{scenario}")
        if scenario == "redirect-metadata":
            return self._send(302, b"", Location="http://169.254.169.254/latest/meta-data/")
        if scenario == "redirect-ok":
            return self._send(302, b"", Location="/img/png")
        if scenario == "oversized-stream":
            return self._stream_forever()
        if scenario == "slow":
            time.sleep(self.server.slow_seconds)
            return self._send(200, png(), "image/png")
        found = body_for(scenario)
        if found is None:
            return self._send(404, b'{"error":"not_found"}')
        return self._send(200, found[0], found[1])

    def _stream_forever(self) -> None:
        """Chunked body without Content-Length that never ends; the client must abort."""
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        chunk = b"\x00" * 65536
        try:
            for _ in range(1000):  # 64 MB at most, far above any cap
                self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
        except OSError:
            return  # the client hung up: expected

    def _scenario(self, scenario: str, count: int, kind: str, cursor: str | None) -> None:
        body = page(kind, cursor)
        if (scenario == "rate-limit-once" and count == 1) or scenario == "rate-limit-always":
            retry = "120" if scenario == "rate-limit-always" else "1"
            return self._send(429, b'{"error":"rate_limited"}', Retry_After=retry)
        if (scenario == "error-once" and count == 1) or scenario == "error-always":
            return self._send(503, b'{"error":"unavailable"}')
        if scenario == "flaky" and count % 4 == 1:
            return self._send(503, b'{"error":"unavailable"}')
        if scenario == "slow" or (scenario == "flaky" and count % 4 == 3):
            time.sleep(self.server.slow_seconds)
        if scenario == "malformed":
            return self._send(200, b'{"items": [')
        if scenario == "wrong-content-type":
            return self._send(200, b"<html></html>", "text/html")
        if scenario == "redirect-metadata":
            return self._send(302, b"", Location="http://169.254.169.254/latest/meta-data/")
        if scenario == "wrong-shape" and body["items"]:
            body["items"][0]["unexpected"] = 1
        if scenario == "float-price" and body["items"]:
            body["items"][0]["price_cents"] = 12.5
        if scenario == "cursor-loop":
            body["next_cursor"] = "loop"
        if scenario == "oversized":
            body["pad"] = "x" * OVERSIZED_BYTES
        return self._send(200, json.dumps(body, separators=(",", ":")).encode())


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, slow_seconds: float) -> None:
        super().__init__((LOOPBACK, port), _Handler)
        self.counts: Counter[str] = Counter()
        self.slow_seconds = slow_seconds
        self._lock = threading.Lock()

    def handle_error(self, request: Any, client_address: Any) -> None:
        return None  # clients that time out on purpose close the socket; stay quiet

    def hit(self, scenario: str) -> int:
        with self._lock:
            self.counts[scenario] += 1
            return self.counts[scenario]


class FixtureServer:
    """Context manager: `with FixtureServer() as server: server.base_url`."""

    def __init__(self, host: str = LOOPBACK, port: int = 0, *, slow_seconds: float = 1.0) -> None:
        if host != LOOPBACK:
            raise ValueError("the fixture server only binds to 127.0.0.1")
        self._server = _Server(port, slow_seconds)
        self._thread = threading.Thread(
            target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
        )

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{LOOPBACK}:{self._server.server_address[1]}"

    @property
    def counts(self) -> Counter[str]:
        return self._server.counts

    def __enter__(self) -> FixtureServer:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def wait(self) -> None:
        self._thread.join()
