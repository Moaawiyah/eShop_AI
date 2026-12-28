"""The internal HTTP server for Prometheus: `GET /metrics` on its own port, in its own threads.

Separate from the API on purpose: nothing routes the storefront to it, and it answers while the
event loop is busy. The server of `prometheus_client` answers every path and starts any number of
threads without a time limit, so this one is small and strict instead. The Watchdog and the API add
small JSON pages (SHOP-090).
"""

from __future__ import annotations

import contextlib
import logging
import socket
import threading
from collections.abc import Callable, Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from typing import Any

from prometheus_client import CONTENT_TYPE_LATEST

logger = logging.getLogger(__name__)
Page = Callable[[], tuple[HTTPStatus, bytes]]  # JSON; runs in the client's thread
READ_LIMIT_SECONDS = 5.0  # for each read and write
CONNECTION_LIMIT_SECONDS = 5.0  # for everything together; a scrape takes milliseconds
MAX_CLIENTS = 4


class _Handler(BaseHTTPRequestHandler):
    timeout = READ_LIMIT_SECONDS
    server: _Server

    def do_GET(self) -> None:
        page = self.server.pages.get(self.path)
        if page is None and self.path != "/metrics":
            self._answer(HTTPStatus.NOT_FOUND, b"")
            return
        try:
            if page is not None:
                self._answer(*page(), content_type="application/json")
                return
            body = self.server.exposition()
        except Exception as error:
            logger.warning("Metrics not rendered (%s)", type(error).__name__)
            self._answer(HTTPStatus.INTERNAL_SERVER_ERROR, b"")
            return
        self._answer(HTTPStatus.OK, body)

    def _answer(
        self, status: HTTPStatus, body: bytes, content_type: str = CONTENT_TYPE_LATEST
    ) -> None:
        self.send_response_only(status)  # without the Server and Date headers
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        """No access log: a scrape every few seconds says nothing."""


def _cut(connection: socket.socket) -> None:
    with contextlib.suppress(OSError):  # already closed
        connection.shutdown(socket.SHUT_RDWR)  # wakes the thread that reads or writes


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        exposition: Callable[[], bytes],
        pages: Mapping[str, Page],
    ) -> None:
        self.exposition = exposition
        self.pages = pages
        self._slots = threading.BoundedSemaphore(MAX_CLIENTS)
        self.address_family = socket.AF_INET6 if ":" in address[0] else socket.AF_INET
        super().__init__(address, _Handler)

    def server_bind(self) -> None:
        """Without the reverse DNS lookup of `HTTPServer`."""
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        """A client that sends one byte at a time meets every read limit, so its connection also
        ends as a whole; otherwise a few of them would hold all slots."""
        deadline = threading.Timer(CONNECTION_LIMIT_SECONDS, _cut, [request])
        deadline.daemon = True
        deadline.start()
        try:
            super().process_request_thread(request, client_address)
        finally:
            deadline.cancel()
            self._slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that left; the default prints a traceback."""


class MetricsServer:
    def __init__(
        self,
        host: str,
        port: int,
        exposition: Callable[[], bytes],
        pages: Mapping[str, Page] | None = None,
    ) -> None:
        self._pages = pages or {}
        self._address = (host, port)
        self._exposition = exposition
        self._server: _Server | None = None

    @property
    def port(self) -> int | None:
        return self._server.server_address[1] if self._server else None

    def start(self) -> None:
        """A port that cannot be used costs the metrics (Prometheus reports the target as down),
        never the shop."""
        try:
            self._server = _Server(self._address, self._exposition, self._pages)
        except OSError as error:
            logger.error("Metrics server not started (%s)", type(error).__name__)
            return
        threading.Thread(target=self._server.serve_forever, name="metrics", daemon=True).start()
        logger.info("Metrics server started (port=%s)", self.port)

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.shutdown()  # waits for the accept loop only: at most half a second
            server.server_close()
