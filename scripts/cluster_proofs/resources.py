"""Memory (approved budget, ADR-0027) and database connections (K8) at rest, under load and during an update.

What is measured, and how the cluster is kept apart from the other stacks: sampler.py.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from . import deploy
from .changes import Changes
from .connections import LIMIT, Connections
from .core import COMPONENT, NAMESPACE, Report, Target, wait_until
from .evidence import Evidence
from .platform import USERS
from .sampler import MIB, Sampler

PROOF = "memory"
BUDGET_SHARE = 0.8  # of Docker's memory: above it the owner decides about 10 GB
PEAK_WORKERS, PEAK_SLOWEST_MS = 40, 15000
# One replacement seldom shows a request that meets a connection the old backend is just closing: before the
# frontend repeated such reads, an independent check saw 2 of 9,007 requests fail in 12 replacements.
REPLACEMENTS = 20
SLOWEST_MS = 3000  # a dropped packet costs 5 s or more, so this separates a slow page from a lost request
PAGES = ("/", "/c/laptops-computers", "/api/v1/products?page_size=24", "/status")
# A page answers 200 also when one of its reads failed: it then shows one of these instead of the content.
# `data-dgst` marks an error boundary in the HTML of React.
FAILED_PART = re.compile(rb"could not be loaded right now|could not load this page|Backend unreachable|Backend not ready"
                         rb"|Status unavailable|data-dgst")
CONTENT = {"/": b'href="/p/', "/c/laptops-computers": b'href="/p/', "/status": b"Backend ready"}
NOT_READY = "200 /status: Backend not ready"
EXPLAINED = "200 /status: not ready, and the backend's database check had failed"
EXPLAINED_SHARE = 0.001  # more would be a slow database, not a computer that was busy for a second (measured: 3 of 48,233)
UNITS = {"Ki": 1 / 1024, "Mi": 1.0, "Gi": 1024.0}


def mebibytes(quantity: str) -> float:
    return float(quantity[:-2]) * UNITS[quantity[-2:]]


def per_pod(target: Target) -> dict[str, int]:
    raw = target.kubectl("get", "--raw", f"/api/v1/nodes/{target.node}/proxy/stats/summary").stdout
    return {f"{p['podRef']['namespace']}/{p['podRef']['name']}": round(p["memory"]["workingSetBytes"] / MIB)
            for p in json.loads(raw)["pods"] if "memory" in p}  # fmt: skip


def memory_kills(target: Target) -> int:
    """Processes killed for lack of memory in the whole node since it started, also in pods that are gone."""
    events = dict(line.split() for line in target.node_exec("cat", "/sys/fs/cgroup/memory.events").splitlines())
    return int(events["oom_kill"])


def measure(target: Target, report: Report, phase: str, seconds: float) -> None:
    with Sampler(target) as sampler:
        time.sleep(seconds)
    report.measurements[phase] = sampler.summary()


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
    """Visitors that open pages one after the other until `finished` is set."""
    started, results, times = time.monotonic(), Counter[str](), []

    def client(number: int) -> None:
        step = number
        while not finished.is_set():
            before, step = time.monotonic(), step + 1
            path = PAGES[step % len(PAGES)]
            request = urllib.request.Request(target.origin + path, headers={"X-Request-ID": uuid.uuid4().hex})
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    result = answer(path, response.status, response.read())
            except urllib.error.HTTPError as error:
                result = str(error.code)
            except OSError as error:  # no answer: time-out, reset or refused connection
                result = f"no answer ({type(error).__name__})"
            times.append(time.monotonic() - before)
            request_id = request.get_header("X-request-id", "")
            if evidence and result not in ("200", NOT_READY):
                evidence.take(result, request_id)
            results[explain(target, result, request_id)] += 1

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(client, range(workers)))
    ordered = sorted(times)
    return {"requests": len(ordered), "per_second": round(len(ordered) / (time.monotonic() - started), 1),
            "workers": workers, "statuses": dict(sorted(results.items())),
            "p95_ms": round(ordered[int(len(ordered) * 0.95)] * 1000), "slowest_ms": round(ordered[-1] * 1000)}  # fmt: skip


def under_load(
    target: Target, report: Report, phase: str, action: Callable[[], object], workers: int = 8, slowest_ms: int = SLOWEST_MS
) -> None:
    finished = threading.Event()
    with Sampler(target) as sampler, Connections(target) as connections, ThreadPoolExecutor() as pool:
        visitors = pool.submit(load, target, finished, workers, Evidence(target, report, phase))
        try:
            action()
        finally:
            finished.set()
        result = visitors.result()
    report.measurements[phase] = sampler.summary() | connections.summary() | result
    honest = result["statuses"].get(EXPLAINED, 0)
    good = set(result["statuses"]) <= {"200", EXPLAINED} and result["slowest_ms"] < slowest_ms
    report.add("under load", f"{phase}: every request is answered, none waits {slowest_ms // 1000} s", good,
               f"{result['statuses']}, p95 {result['p95_ms']} ms, slowest {result['slowest_ms']} ms")  # fmt: skip
    report.add("under load", f"{phase}: the backend was seldom not ready", honest <= result["requests"] * EXPLAINED_SHARE,
               f"{honest} of {result['requests']} requests, each explained by its log")  # fmt: skip


def second_tag(target: Target) -> str:
    """The same images under the tag of an imaginary next commit, so that an upgrade replaces every pod."""
    tag = target.image_tag[::-1]
    for component in ("backend", "frontend"):
        name = f"docker.io/eshop-local/{component}"
        target.node_exec("ctr", "-n", "k8s.io", "images", "tag", "--force", f"{name}:{target.image_tag}", f"{name}:{tag}")
    return tag


def update(target: Target, tag: str) -> None:
    """The documented update: the migration first, then new pods."""
    deploy.app(target, tag=tag)
    time.sleep(8)  # the old pods serve for 5 to 6 s more; connections to them must end cleanly


def replace_backend(target: Target, times: int) -> None:
    """New backend pods one after the other. Each time the old one is gone before the next starts, as in a real update."""
    for _ in range(times):
        target.kubectl("-n", NAMESPACE, "rollout", "restart", "deployment/backend")
        target.kubectl("-n", NAMESPACE, "rollout", "status", "deployment/backend", "--timeout=120s")
        if not wait_until(lambda: len(target.get("pods", "-l", f"{COMPONENT}=backend")["items"]) == 1, 60):
            raise RuntimeError("the old backend pod did not stop")


def update_often(target: Target, tag: str) -> None:
    update(target, tag)
    replace_backend(target, REPLACEMENTS)


def prove(target: Target, report: Report, seconds: float) -> None:
    measured = report.measurements
    with Connections(target) as connections:
        measure(target, report, "application_idle", seconds)
    measured["application_idle"] |= connections.summary()
    measured["pods_idle"] = per_pod(target)
    under_load(target, report, "application_load", lambda: time.sleep(seconds))
    measured["pods_load"] = per_pod(target)
    tag = second_tag(target)
    with Changes(target, Evidence(target, report, "application_update, changes")) as changes:
        under_load(target, report, "application_update", lambda: update_often(target, tag))
    changes.judge(report, "application_update")
    measured["application_update"]["backend_replacements"] = REPLACEMENTS + 1
    images = {c["image"] for p in target.get("pods", "-l", f"{COMPONENT} in (backend,frontend)")["items"]
              for c in p["spec"]["containers"]}  # fmt: skip
    report.add("under load", "the update replaced the pods", images == {f"eshop-local/{c}:{tag}" for c in ("backend", "frontend")})
    # Far more than the approved load: only for the connections and the memory, so with a wide limit for the time.
    under_load(target, report, "application_peak", lambda: update(target, target.image_tag), PEAK_WORKERS, PEAK_SLOWEST_MS)
    total = int(target.node_exec("grep", "MemTotal", "/proc/meminfo").split()[1]) / 1024
    measured["docker_total"] = round(total)
    measured["node_disk_mib"] = int(target.node_exec("du", "-sxm", "/var").split()[0])  # images, database, logs

    budget = total * BUDGET_SHARE
    phases = ("cluster_empty", "application_idle", "application_load", "application_update", "application_peak")
    peak = max(measured[phase]["docker_peak"] for phase in phases if phase in measured)
    measured["budget"] = round(budget)
    report.add(PROOF, "all of Docker stays below 80% of its memory", peak < budget, f"peak {peak} of {budget:.0f} MiB")
    used = max(measured[phase]["connections_peak"] for phase in phases[1:])
    application = max(measured[phase]["application_connections_peak"] for phase in phases[1:])
    report.add("database connections", f"never more than {LIMIT} by the application, of 100", application <= LIMIT,
               f"application {application}, all roles {used}")  # fmt: skip
    limits = requests = 0.0
    restarts = 0
    for pod in target.get("pods")["items"]:
        restarts += sum(status["restartCount"] for status in pod["status"].get("containerStatuses", []))
        if pod["metadata"]["labels"].get(COMPONENT) in USERS:
            for container in pod["spec"]["containers"]:
                limits += mebibytes(container["resources"]["limits"]["memory"])
                requests += mebibytes(container["resources"]["requests"]["memory"])
    measured["application_limits"], measured["application_requests"] = round(limits), round(requests)
    killed = memory_kills(target)
    report.add(PROOF, "nothing in the cluster was killed for lack of memory", killed == 0,
               f"{killed} kills since the cluster started, {restarts} restarts")  # fmt: skip
