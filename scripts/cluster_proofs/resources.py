"""Memory of the cluster at rest, during an update and under load (approved budget, ADR-0027).

`node` is the working set of the kind node: everything the cluster needs. `docker` is all memory in use in
Docker, including the other stacks on this computer, so it is what decides whether 8 GB is enough.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .core import COMPONENT, NAMESPACE, Report, Target

PROOF = "memory"
MIB = 1024 * 1024
BUDGET_SHARE = 0.8  # of Docker's memory: above it the owner decides about 10 GB
SAMPLE = (
    "cat /sys/fs/cgroup/memory.current; grep -w inactive_file /sys/fs/cgroup/memory.stat; "
    "grep -E 'MemTotal|MemAvailable' /proc/meminfo"
)
SLOWEST_MS = 3000  # a dropped packet costs 5 s or more, so this separates a slow page from a lost request
PAGES = ("/", "/c/laptops-computers", "/api/v1/products?page_size=24", "/status")
UNITS = {"Ki": 1 / 1024, "Mi": 1.0, "Gi": 1024.0}


def mebibytes(quantity: str) -> float:
    return float(quantity[:-2]) * UNITS[quantity[-2:]]


class Sampler:
    """Samples the node about once a second while the `with` block runs."""

    def __init__(self, target: Target) -> None:
        self.target, self.node, self.docker = target, [0.0], [0.0]
        self.stop = threading.Event()
        self.error: Exception | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _sample(self) -> None:
        current, inactive, total, available = (
            int(part.split()[-2] if part.endswith("kB") else part.split()[-1])
            for part in self.target.node_exec("sh", "-c", SAMPLE).strip().splitlines()
        )
        self.node.append((current - inactive) / MIB)
        self.docker.append((total - available) / 1024)

    def _run(self) -> None:
        try:
            while not self.stop.is_set():
                self._sample()
                time.sleep(0.8)
        except Exception as error:  # a thread would swallow it; a measurement with a gap must fail
            self.error = error

    def __enter__(self) -> Sampler:
        self.thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop.set()
        self.thread.join()
        if self.error:
            raise RuntimeError("the memory measurement stopped early") from self.error

    def summary(self) -> dict[str, float]:
        node, docker = self.node[1:], self.docker[1:]
        return {"samples": len(node), "node_mean": round(sum(node) / len(node)), "node_peak": round(max(node)),
                "docker_mean": round(sum(docker) / len(docker)), "docker_peak": round(max(docker))}  # fmt: skip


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


def load(target: Target, finished: threading.Event, workers: int = 8) -> dict[str, Any]:
    """Visitors that open pages one after the other until `finished` is set."""
    started, results, times = time.monotonic(), Counter[str](), []

    def client(number: int) -> None:
        step = number
        while not finished.is_set():
            before, step = time.monotonic(), step + 1
            try:
                with urllib.request.urlopen(target.origin + PAGES[step % len(PAGES)], timeout=30) as response:
                    response.read()
                    results[str(response.status)] += 1
            except urllib.error.HTTPError as error:
                results[str(error.code)] += 1
            except OSError as error:  # no answer: time-out, reset or refused connection
                results[f"no answer ({type(error).__name__})"] += 1
            times.append(time.monotonic() - before)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(client, range(workers)))
    ordered = sorted(times)
    return {"requests": len(ordered), "per_second": round(len(ordered) / (time.monotonic() - started), 1),
            "workers": workers, "statuses": dict(sorted(results.items())),
            "p95_ms": round(ordered[int(len(ordered) * 0.95)] * 1000), "slowest_ms": round(ordered[-1] * 1000)}  # fmt: skip


def under_load(target: Target, report: Report, phase: str, action: Callable[[], object]) -> None:
    finished = threading.Event()
    with Sampler(target) as sampler, ThreadPoolExecutor() as pool:
        visitors = pool.submit(load, target, finished)
        try:
            action()
        finally:
            finished.set()
        result = visitors.result()
    report.measurements[phase] = sampler.summary() | result
    good = set(result["statuses"]) == {"200"} and result["slowest_ms"] < SLOWEST_MS
    report.add("under load", f"{phase}: every request is answered, none waits {SLOWEST_MS // 1000} s", good,
               f"{result['statuses']}, p95 {result['p95_ms']} ms, slowest {result['slowest_ms']} ms")  # fmt: skip


def replace_pods(target: Target) -> None:
    deployments = ("deployment/backend", "deployment/frontend", "deployment/worker")
    target.kubectl("-n", NAMESPACE, "rollout", "restart", *deployments)
    for deployment in deployments:
        target.kubectl("-n", NAMESPACE, "rollout", "status", deployment, "--timeout=180s")
    time.sleep(8)  # the old pods serve for 5 s more; connections to them must end cleanly


def prove(target: Target, report: Report, seconds: float) -> None:
    measured = report.measurements
    measure(target, report, "application_idle", seconds)
    measured["pods_idle"] = per_pod(target)
    under_load(target, report, "application_load", lambda: time.sleep(seconds))
    measured["pods_load"] = per_pod(target)
    under_load(target, report, "application_update", lambda: replace_pods(target))
    total = int(target.node_exec("grep", "MemTotal", "/proc/meminfo").split()[1]) / 1024
    measured["docker_total"] = round(total)

    budget = total * BUDGET_SHARE
    phases = ("cluster_empty", "application_idle", "application_update", "application_load")
    peak = max(measured[phase]["docker_peak"] for phase in phases if phase in measured)
    measured["budget"] = round(budget)
    report.add(PROOF, "all of Docker stays below 80% of its memory", peak < budget, f"peak {peak} of {budget:.0f} MiB")
    limits = requests = 0.0
    restarts = 0
    for pod in target.get("pods")["items"]:
        restarts += sum(status["restartCount"] for status in pod["status"].get("containerStatuses", []))
        if pod["metadata"]["labels"].get(COMPONENT) in ("postgres", "redis", "backend", "worker", "frontend"):
            for container in pod["spec"]["containers"]:
                limits += mebibytes(container["resources"]["limits"]["memory"])
                requests += mebibytes(container["resources"]["requests"]["memory"])
    measured["application_limits"], measured["application_requests"] = round(limits), round(requests)
    killed = memory_kills(target)
    report.add(PROOF, "nothing in the cluster was killed for lack of memory", killed == 0,
               f"{killed} kills since the cluster started, {restarts} restarts")  # fmt: skip
