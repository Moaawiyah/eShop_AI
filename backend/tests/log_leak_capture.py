"""Log capture and secret collection for the log leakage scan (SHOP-082; AC-036).

Registered through `pytest_plugins` in `tests/conftest.py`, so the backend shards and
`tests/ai` both use it. It does nothing unless `LOG_LEAK_SCAN_DIR` is set (CI sets it; see
docs/DEVELOPMENT.md). When set:

* every log record of the whole session is written, formatted by the application's own
  `JsonFormatter` (redaction included), to `$LOG_LEAK_SCAN_DIR/pytest.log`;
* secret values seen at run time are appended to `$LOG_LEAK_SECRETS_FILE` (default: a sibling
  file `<dir>-secrets.txt`, mode 0600, never uploaded): values from `secrets.token_urlsafe`
  and `token_hex` (session IDs, CSRF and reset tokens), sensitive keys of HTTP request and
  response bodies, cookies and auth headers seen through httpx (every test client), and
  secret settings values;
* output of the processes the tests spawn (worker, MCP server) is appended to `<dir>/<source>.log`
  by the tests that own them (`capture_process_output`), with the secrets of their environment;
* `scripts/log_leak_scan.py` then scans the log for those values and for generic patterns.

Each log line carries `t`, an index into `<secrets file>.tests` (test node IDs), so a finding
can be traced to its test without putting node IDs (which may hold parameters) in the log.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import threading
from collections.abc import Callable, Mapping
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.core.logging import JsonFormatter
from app.core.redaction import REDACTED, is_sensitive
from app.core.settings import Settings

MIN_RUNTIME_LENGTH = 8
MIN_GENERATED_LENGTH = 20  # skips short, non-secret IDs such as `token_hex(8)` stream slots
_LOCK = threading.Lock()


class Collector:
    """Appends unique secret values, one `label<TAB>value` per line, to a private file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.seen: set[str] = set()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        self.handle = os.fdopen(fd, "w", encoding="utf-8", buffering=1)

    def add(self, value: object, label: str, minimum: int = MIN_RUNTIME_LENGTH) -> None:
        if not isinstance(value, str) or len(value) < minimum or value == REDACTED:
            return
        if "\n" in value or "\t" in value:
            return
        with _LOCK:
            if value not in self.seen:
                self.seen.add(value)
                self.handle.write(f"{label}\t{value}\n")

    def add_sensitive_json(self, node: Any, label: str) -> None:
        """Values under sensitive keys of a (nested) JSON document."""
        if isinstance(node, dict):
            for key, value in node.items():
                if is_sensitive(str(key)):
                    self.add_values(value, str(key))
                else:
                    self.add_sensitive_json(value, label)
        elif isinstance(node, list):
            for item in node:
                self.add_sensitive_json(item, label)

    def add_values(self, node: Any, label: str) -> None:
        if isinstance(node, str):
            self.add(node, label)
        elif isinstance(node, dict):
            self.add_sensitive_json(node, label)
        elif isinstance(node, list):
            for item in node:
                self.add_values(item, label)

    def add_cookie_header(self, header: str, label: str) -> None:
        jar: SimpleCookie = SimpleCookie()
        try:
            jar.load(header)
        except Exception:
            return
        for name, morsel in jar.items():
            self.add(morsel.value, f"{label}:{name}")

    def close(self) -> None:
        self.handle.close()


class IndexedJsonFormatter(JsonFormatter):
    """The application formatter plus `t`, the running test's index (the record is not touched:
    tests assert on the exact fields of the records they capture)."""

    current = 0

    def format(self, record: logging.LogRecord) -> str:
        return f'{super().format(record)[:-1]}, "t": {self.current}}}'


class State:
    collector: Collector | None = None
    handler: logging.Handler | None = None
    formatter: IndexedJsonFormatter = IndexedJsonFormatter("eshop-backend-tests")
    tests: list[str] = []  # noqa: RUF012 - module-level singleton state
    restore: list[Callable[[], None]] = []  # noqa: RUF012


def capture_process_output(
    source: str, output: str | Path, env: Mapping[str, str] | None = None
) -> None:
    """Keep what a spawned process wrote, and the secrets it was started with, for the scan."""
    directory = os.environ.get("LOG_LEAK_SCAN_DIR")
    if not directory or State.collector is None:
        return
    for name, value in (env or {}).items():
        if is_sensitive(name):
            State.collector.add(value, f"env:{name}")
    with (Path(directory) / f"{source}.log").open("a", encoding="utf-8") as handle:
        handle.write(output.read_text(errors="replace") if isinstance(output, Path) else output)


def _body_json(content: bytes | None) -> Any:
    if not content:
        return None
    try:
        return json.loads(content)
    except ValueError:
        return None


def _observe_request(collector: Collector, request: httpx.Request) -> None:
    for name in ("authorization", "x-csrf-token", "x-api-key", "x-mcp-token"):
        value = request.headers.get(name)
        if value:
            collector.add(value.split(" ", 1)[-1], name)
    if cookie := request.headers.get("cookie"):
        collector.add_cookie_header(cookie, "cookie")
    if hasattr(request, "_content"):
        collector.add_sensitive_json(_body_json(request.content), "request")


def _observe_response(collector: Collector, response: httpx.Response) -> None:
    for header in response.headers.get_list("set-cookie"):
        collector.add_cookie_header(header, "set-cookie")
    if hasattr(response, "_content"):
        collector.add_sensitive_json(_body_json(response.content), "response")


def _patch_httpx(collector: Collector) -> None:
    sync_send, async_send = httpx.Client.send, httpx.AsyncClient.send

    def send(self: httpx.Client, request: httpx.Request, **kwargs: Any) -> httpx.Response:
        _observe_request(collector, request)
        response = sync_send(self, request, **kwargs)
        _observe_response(collector, response)
        return response

    async def asend(
        self: httpx.AsyncClient, request: httpx.Request, **kwargs: Any
    ) -> httpx.Response:
        _observe_request(collector, request)
        response = await async_send(self, request, **kwargs)
        _observe_response(collector, response)
        return response

    httpx.Client.send, httpx.AsyncClient.send = send, asend  # type: ignore[method-assign,assignment]
    State.restore.append(lambda: setattr(httpx.Client, "send", sync_send))
    State.restore.append(lambda: setattr(httpx.AsyncClient, "send", async_send))


def _patch_secrets(collector: Collector) -> None:
    for name in ("token_urlsafe", "token_hex"):
        original = getattr(secrets, name)

        def wrapper(nbytes: int | None = None, _original: Callable[..., str] = original) -> str:
            value = _original(nbytes)
            collector.add(value, "generated-token", MIN_GENERATED_LENGTH)
            return value

        setattr(secrets, name, wrapper)
        State.restore.append(lambda n=name, o=original: setattr(secrets, n, o))


def _patch_settings(collector: Collector) -> None:
    original = Settings.__init__

    def init(self: Settings, *args: Any, **kwargs: Any) -> None:
        original(self, *args, **kwargs)
        for name in type(self).model_fields:
            value = getattr(self, name, None)
            if isinstance(value, SecretStr):
                collector.add(value.get_secret_value(), f"setting:{name}")
            elif isinstance(value, str) and is_sensitive(name):
                collector.add(value, f"setting:{name}")

    Settings.__init__ = init  # type: ignore[method-assign]
    State.restore.append(lambda: setattr(Settings, "__init__", original))


def pytest_configure(config: pytest.Config) -> None:
    directory = os.environ.get("LOG_LEAK_SCAN_DIR")
    if not directory:
        return
    log_dir = Path(directory)
    log_dir.mkdir(parents=True, exist_ok=True)
    secrets_path = Path(os.environ.get("LOG_LEAK_SECRETS_FILE") or f"{log_dir}-secrets.txt")
    secrets_path.parent.mkdir(parents=True, exist_ok=True)
    State.collector = Collector(secrets_path)

    handler = logging.FileHandler(log_dir / "pytest.log", mode="w", encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(State.formatter)
    root = logging.getLogger()
    root.addHandler(handler)
    if root.level == logging.NOTSET or root.level > logging.INFO:
        root.setLevel(logging.INFO)
    State.handler = handler
    _patch_httpx(State.collector)
    _patch_secrets(State.collector)
    _patch_settings(State.collector)


def pytest_runtest_logstart(nodeid: str, location: object) -> None:
    if State.collector is not None:
        State.tests.append(nodeid)
        State.formatter.current = len(State.tests)


def pytest_unconfigure(config: pytest.Config) -> None:
    collector = State.collector
    if collector is None:
        return
    prompts = sys.modules.get("app.modules.ai.prompts")
    if prompts is not None:  # the per-process prompt canary must never appear in a log either
        collector.add(getattr(prompts, "CANARY", None), "prompt-canary")
    for undo in reversed(State.restore):
        undo()
    State.restore.clear()
    if State.handler is not None:
        logging.getLogger().removeHandler(State.handler)
        State.handler.close()
    collector.close()
    Path(f"{collector.path}.tests").write_text(
        "\n".join(f"{i}\t{node}" for i, node in enumerate(State.tests, start=1)) + "\n",
        encoding="utf-8",
    )
    State.collector = State.handler = None
