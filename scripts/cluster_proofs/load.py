"""Visitors that open pages during a proof, and what counts as a good answer (SHOP-086)."""

from __future__ import annotations

import http.client
import json
import random
import re
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from .browser import Connection
from .core import COMPONENT, NAMESPACE, Target
from .evidence import Evidence

# No product page: known fault M8-11, /p/<slug> never finishes when the backend answers 500. It would hold a visitor for
# 30 s and look like a lost request. So this load says nothing about product pages during an update.
PAGES = ("/", "/c/laptops-computers", "/api/v1/products?page_size=24", "/status")
# A page answers 200 also when one of its reads failed: it then shows one of these instead of the content.
# `data-dgst` marks an error boundary in the HTML of React.
FAILED_PART = re.compile(rb"could not be loaded right now|could not load this page|Backend unreachable|Backend not ready"
                         rb"|Status unavailable|data-dgst")
CONTENT = {"/": b'href="/p/', "/c/laptops-computers": b'href="/p/', "/status": b"Backend ready"}
NOT_READY = "200 /status: Backend not ready"
EXPLAINED = "200 /status: not ready, and the backend's database check had failed"
EXPLAINED_SHARE = 0.001  # more would be a slow database, not a computer that was busy for a second (measured: 3 of 48,233)


def answer(path: str, status: int, body: bytes) -> str:
    """The status, or what is wrong with a page that arrived without a part of its content."""
    if status == 200 and path in CONTENT:
        if failed := FAILED_PART.search(body):
            return f"200 {path}: {failed[0].decode()}"
        if CONTENT[path] not in body:
            return f"200 {path}: content missing"
    return str(status)


def explained(text: str, request_id: str) -> bool:
    """Whether the logs of the backends (`kubectl logs --prefix`) prove an honest "not ready": the pod that answered this
    request with 503 reports a failed check of its database within 2 s, and wasn't stopping."""
    lines = []
    for line in text.splitlines():
        pod, _, entry = line.partition(" ")
        try:
            lines.append((pod, json.loads(entry)))
        except ValueError:
            continue
    mine = [(pod, datetime.fromisoformat(e["timestamp"])) for pod, e in lines
            if e.get("correlation_id") == request_id and e.get("route") == "/health/ready" and e.get("status_code") == 503]  # fmt: skip
    stopping = {pod for pod, e in lines if e["event"] == "Readiness withdrawn"}
    return any(pod == other and pod not in stopping and e["event"] == "Database readiness check failed"
               and abs((datetime.fromisoformat(e["timestamp"]) - at).total_seconds()) < 2
               for pod, at in mine for other, e in lines)  # fmt: skip


def explain(target: Target, result: str, request_id: str) -> str:
    """Asks at once, while the pod still exists. What cannot be proven stays a failure."""
    if result != NOT_READY:
        return result
    time.sleep(2)
    logs = target.kubectl("-n", NAMESPACE, "logs", "-l", f"{COMPONENT}=backend", "--prefix", "--tail=-1", "--since=30s", check=False)
    return EXPLAINED if explained(logs.stdout, request_id) else result


def load(target: Target, finished: threading.Event, workers: int = 8, evidence: Evidence | None = None) -> dict[str, Any]:
    """Visitors that open pages one after the other until `finished` is set. Each keeps its connection, as a browser does."""
    started, results, times = time.monotonic(), Counter[str](), []

    def client(number: int) -> None:
        step, connection = number, Connection(target.origin)
        while not finished.is_set():
            before, step = time.monotonic(), step + 1
            path = PAGES[step % len(PAGES)]
            request_id = uuid.uuid4().hex
            try:
                response = connection.send("GET", path, None, {"X-Request-ID": request_id})
                result = answer(path, response.status, response.read())
            except (OSError, http.client.HTTPException) as error:  # no answer: time-out, reset or refused connection
                result = f"no answer ({type(error).__name__})"
            times.append(time.monotonic() - before)
            if evidence and result not in ("200", NOT_READY):
                evidence.take(result, request_id)
            if result != "200":
                connection.http.close()  # looking at the logs takes longer than an unused connection stays open
            results[explain(target, result, request_id)] += 1
            finished.wait(random.uniform(0, 0.05))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(client, range(workers)))
    ordered = sorted(times)
    return {"requests": len(ordered), "per_second": round(len(ordered) / (time.monotonic() - started), 1),
            "workers": workers, "statuses": dict(sorted(results.items())),
            "p95_ms": round(ordered[int(len(ordered) * 0.95)] * 1000), "slowest_ms": round(ordered[-1] * 1000)}  # fmt: skip
