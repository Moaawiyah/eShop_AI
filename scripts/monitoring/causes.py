"""How each problem is caused in the throwaway copy of the shop, and how it ends (SHOP-089). Real causes: nothing here writes
a metric. Those inside the API are in causes_api.py. Not covered: a worker that never started, because the copy has one from
its first minute. That rule (WorkerStale, never_started) is tested with promtool only."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field

from cluster_proofs import deploy, migrations, outages
from cluster_proofs.browser import Browser
from cluster_proofs.core import NAMESPACE, Target
from cluster_proofs.safeguards import VERSIONS

from .causes_api import broken_assistant, hanging_api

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


def before_the_last_table() -> str:
    """The revision before the newest migration that creates a table. A later one might succeed twice, a grant for example."""
    numbers = sorted(path.name.split("_")[0] for path in VERSIONS.glob("[0-9]*.py") if "op.create_table(" in path.read_text(encoding="utf-8"))
    return f"{int(numbers[-1]) - 1:04d}"


@contextmanager
def failed_migration(target: Target) -> Iterator[None]:
    """The database claims to lack a table that it has, so an update fails and changes nothing. Then the same update again, for good."""
    head = migrations.admin(target, migrations.VERSION)
    migrations.set_version(target, before_the_last_table())
    try:
        if deploy.app(target, check=False).returncode == 0:
            raise RuntimeError("the migration did not fail")
        yield
    finally:
        migrations.set_version(target, head)
        deploy.app(target)


NO_MAIL = ("none",)


@dataclass(frozen=True)
class Cause:
    alerts: tuple[str, ...]  # all of these have to fire; a second word is a label that it needs
    run: Callable[[Target], object]
    seconds: int  # until the last one has to fire
    mails: tuple[str, ...] = field(default=())  # the only alerts that may write a mail; default: the same

    def writes(self) -> tuple[str, ...]:
        return () if self.mails == NO_MAIL else self.mails or self.alerts


CAUSES: dict[str, Cause] = {  # their order is in rounds.py
    "failed import": Cause(("ImportFailed", "DeadLettersGrowing"), failed_import, 180),
    "failed migration": Cause(("MigrationFailed",), failed_migration, 240),
    "too many connections": Cause(("DatabaseConnectionsHigh",), lambda t: python(t, HOLD, "78"), 300),
    "slow catalog": Cause(("HighLatency area=catalog",), slow_catalog, 600),
    "failing catalog": Cause(("HighErrorRate",), failing_catalog, 360),
    "broken assistant": Cause(("AiProviderErrors", "HighLatency area=assistant"), broken_assistant, 660),
    "missing numbers": Cause(("MetricsSourceFailing source=database",), lambda t: without(t, SLOTS, "job_schedule_slots", "eshop_watchdog"), 300),
    "Watchdog away": Cause(("WatchdogStale",), lambda t: scaled_down(t, "deployment/watchdog"), 240),
    "restarted worker": Cause(("PodRestarting container=worker",), killed_worker, 420),
    "missed schedule": Cause(("ScheduleOverdue",), missed_schedule, 600),
    "no sign of life": Cause(("WorkerStale state=hung",), lambda t: without(t, "INSERT, UPDATE", "worker_heartbeats"), 300),
    "storefront away": Cause(("WorkloadUnavailable container=frontend",), lambda t: scaled_down(t, "deployment/frontend"), 360),
    "mail catcher away": Cause(  # the first is the mail that cannot be sent
        ("WorkloadUnavailable container=mailpit", "MonitoringPipelineFailing"), lambda t: scaled_down(t, "deployment/mailpit"), 780, NO_MAIL
    ),
    "full pool": Cause(("DatabasePoolSaturated job=api",), full_pool, 300),
    "worker away": Cause(("TargetDown job=worker", "WatchdogFinding component=queue"), stopped_worker, 660, ("TargetDown job=worker",)),  # one outage, one mail
    "hanging API": Cause(("TargetDown job=api", "WatchdogFinding component=api"), hanging_api, 420, ("TargetDown job=api",)),
    "Redis away": Cause(("DependencyDown dependency=redis",), lambda t: scaled_down(t, "deployment/redis"), 240),
    "database away": Cause(("DependencyDown dependency=database",), lambda t: scaled_down(t, "statefulset/postgres"), 240),
}
