"""How each problem is caused in the throwaway copy of the shop, and how it ends (SHOP-089). Real causes: nothing here writes
a metric. Not covered: AiProviderErrors and HighLatency of the assistant, because the mock provider has no way to fail or
to be slow; a worker that never started and an API that hangs. Their rules are tested with promtool only."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field

from cluster_proofs import outages
from cluster_proofs.browser import Browser
from cluster_proofs.core import NAMESPACE, Target

PRODUCTS = "/api/v1/products?page_size=1"
SLOTS = "SELECT (schedule_name, slot_start)"  # all that the Watchdog may read of that table (migration 0028)
# Ends when its input ends, so nothing stays behind when the proof is interrupted.
HOLD = """
import os, sys, psycopg
held = [psycopg.connect(host="postgres", dbname="eshop", user="eshop_app", password=os.environ["POSTGRES_PASSWORD"])
        for _ in range(int(sys.argv[1]))]
print("ready", flush=True); sys.stdin.read()
"""
LOCK = """
import os, sys, threading, time, psycopg
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
with psycopg.connect(host="postgres", dbname="eshop", user="eshop_app", password=os.environ["POSTGRES_PASSWORD"], autocommit=True) as c:
    print("ready", flush=True)
    while True:
        with c.transaction():
            c.execute("LOCK TABLE products IN ACCESS EXCLUSIVE MODE"); time.sleep(float(sys.argv[1]))
        time.sleep(0.05)
"""


def sql(target: Target, statement: str) -> None:
    """As the superuser, inside the pod of PostgreSQL."""
    target.kubectl("-n", NAMESPACE, "exec", "statefulset/postgres", "--", "psql", "-U", "postgres", "-d", "eshop",
                   "-v", "ON_ERROR_STOP=1", "-qc", statement)  # fmt: skip


@contextmanager
def without(target: Target, right: str, table: str, role: str = "eshop_app") -> Iterator[None]:
    sql(target, f"REVOKE {right} ON {table} FROM {role}")
    try:
        yield
    finally:
        sql(target, f"GRANT {right} ON {table} TO {role}")


@contextmanager
def python(target: Target, code: str, argument: str) -> Iterator[None]:
    command = ["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}", "-n", NAMESPACE,
               "exec", "-i", "deployment/backend", "--", "python", "-c", code, argument]  # fmt: skip
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as run:
        try:
            assert run.stdin and run.stdout
            if run.stdout.readline().strip() != "ready":
                raise RuntimeError("the cause of the problem did not start")
            yield
        finally:
            with suppress(OSError):
                run.stdin.close()  # type: ignore[union-attr]


@contextmanager
def visitors(target: Target, count: int, pause: float = 0.5) -> Iterator[None]:
    """Requests for products, by several visitors at the same time."""
    done = threading.Event()

    def visit() -> None:
        while not done.wait(pause):
            Browser(target).call("GET", PRODUCTS)

    threads = [threading.Thread(target=visit, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    try:
        yield
    finally:
        done.set()
        for thread in threads:
            thread.join(40)


@contextmanager
def scaled_down(target: Target, workload: str) -> Iterator[None]:
    target.kubectl("-n", NAMESPACE, "scale", workload, "--replicas=0")
    try:
        yield
    finally:
        target.kubectl("-n", NAMESPACE, "scale", workload, "--replicas=1")
        target.kubectl("-n", NAMESPACE, "rollout", "status", workload, "--timeout=180s")


@contextmanager
def failed_import(target: Target) -> Iterator[None]:
    """A job for an import that does not exist, with one attempt. The alert about dead letters looks back an hour; at the
    end this one becomes older, so that the next proof does not have to wait for it."""
    sql(target, "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at) "
                "VALUES ('import_products', '{}', 'queued', 0, 1, now())")  # fmt: skip
    try:
        yield
    finally:
        sql(target, "UPDATE jobs SET dead_lettered_at = dead_lettered_at - interval '2 hours' WHERE dead_lettered_at IS NOT NULL")


@contextmanager
def stopped_worker(target: Target) -> Iterator[None]:
    """With a harmless job that nobody takes, so the Watchdog finds a waiting queue after 5 minutes."""
    with scaled_down(target, "deployment/worker"):
        sql(target, "INSERT INTO jobs (job_type, payload, status, attempts, max_attempts, run_at) "
                    "VALUES ('cleanup.sessions', '{}', 'queued', 0, 3, now())")  # fmt: skip
        yield


@contextmanager
def killed_worker(target: Target) -> Iterator[None]:
    outages.signal(target, "TERM", outages.processes(target, "worker", "-f", "^python -m app.worker$"))
    yield


@contextmanager
def missed_schedule(target: Target) -> Iterator[None]:
    with without(target, "INSERT", "job_schedule_slots"):
        sql(target, "DELETE FROM job_schedule_slots")
        yield


@contextmanager
def slow_catalog(target: Target) -> Iterator[None]:
    with python(target, LOCK, "0.8"), visitors(target, 3):
        yield


@contextmanager
def full_pool(target: Target) -> Iterator[None]:
    with python(target, LOCK, "4"), visitors(target, 30, 0.05):
        yield


@contextmanager
def failing_catalog(target: Target) -> Iterator[None]:
    with without(target, "SELECT", "products"), visitors(target, 2):
        yield


@dataclass(frozen=True)
class Cause:
    alerts: tuple[str, ...]  # all of these have to fire
    run: Callable[[Target], object]
    seconds: int  # until the last one has to fire
    mails: tuple[str, ...] = field(default=())  # the only alerts that may write a mail; default: the same


CAUSES: dict[str, Cause] = {  # effects first: a cause stays for 6 minutes and would silence them
    "failed import": Cause(("ImportFailed", "DeadLettersGrowing"), failed_import, 180),
    "too many connections": Cause(("DatabaseConnectionsHigh",), lambda t: python(t, HOLD, "78"), 300),
    "slow catalog": Cause(("HighLatency",), slow_catalog, 600),
    "failing catalog": Cause(("HighErrorRate",), failing_catalog, 360),
    "missing numbers": Cause(("MetricsSourceFailing",), lambda t: without(t, SLOTS, "job_schedule_slots", "eshop_watchdog"), 300),
    "Watchdog away": Cause(("WatchdogStale",), lambda t: scaled_down(t, "deployment/watchdog"), 240),
    "restarted worker": Cause(("PodRestarting",), killed_worker, 300),
    "missed schedule": Cause(("ScheduleOverdue",), missed_schedule, 600),
    "no sign of life": Cause(("WorkerStale",), lambda t: without(t, "INSERT, UPDATE", "worker_heartbeats"), 300),
    "mail catcher away": Cause(("MonitoringPipelineFailing",), lambda t: scaled_down(t, "deployment/mailpit"), 420, ("none",)),
    "full pool": Cause(("DatabasePoolSaturated",), full_pool, 300),
    "worker away": Cause(("TargetDown", "WatchdogFinding"), stopped_worker, 660, ("TargetDown",)),  # one outage, one mail
    "Redis away": Cause(("DependencyDown",), lambda t: scaled_down(t, "deployment/redis"), 240),
    "database away": Cause(("DependencyDown",), lambda t: scaled_down(t, "statefulset/postgres"), 240),
}
