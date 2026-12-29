"""Migrations that fail, meet each other, or find a database that is newer than the image (risk K6)."""

from __future__ import annotations

import subprocess
from typing import Any

from watchdog_account import OWNER

from . import deploy
from .browser import Customer
from .core import COMPONENT, NAMESPACE, Report, Target, wait_until
from .resources import second_tag
from .rotation import works
from .schema_versions import before_the_last_table, migrations

PROOF = "migration"
LOCK_KEY = 0x6553_686F_704D_4947  # migration_guard.py
HOLD_SECONDS = 20
VERSION = "select version_num from alembic_version"


def admin(target: Target, sql: str) -> str:
    """As the migration role in the pod of PostgreSQL, which needs no password there."""
    return target.kubectl("-n", NAMESPACE, "exec", "postgres-0", "--", "psql", "--no-psqlrc", "-At", "-v", "ON_ERROR_STOP=1",
                          f"--username={OWNER}", "--dbname=eshop", "-c", sql).stdout.strip()  # fmt: skip


def set_version(target: Target, revision: str) -> None:
    admin(target, f"update alembic_version set version_num = '{revision}'")


def workloads(target: Target) -> dict[str, tuple[str, str]]:
    """Component -> (pod, image) of everything the application runs, without pods that are stopping."""
    pods = [p for p in target.get("pods", "-l", f"{COMPONENT} in (backend,worker,frontend)")["items"]
            if "deletionTimestamp" not in p["metadata"]]  # fmt: skip
    return {p["metadata"]["labels"][COMPONENT]: (p["metadata"]["name"], p["spec"]["containers"][0]["image"]) for p in pods}


def job_log(target: Target) -> str:
    return target.kubectl("-n", NAMESPACE, "logs", "job/migrate", check=False).stdout


def prove_failure(target: Target, report: Report, customer: Customer, head: str, tag: str) -> None:
    """The database claims to lack a table that it has, so the update stops at the first statement of that migration."""
    running, before = workloads(target), before_the_last_table()
    set_version(target, before)
    failed = deploy.app(target, "--set", "features.assistant=false", tag=tag, check=False)
    reason = [line for line in job_log(target).splitlines() if "already exists" in line]
    report.add(PROOF, "a failing migration makes the update fail and its log says why", failed.returncode != 0 and bool(reason),
               reason[0][-120:] if reason else "no reason in the log")  # fmt: skip
    report.add(PROOF, "every pod of the old version keeps running, the worker too", workloads(target) == running and len(running) == 3)
    report.add(PROOF, "the failed migration left no change", admin(target, VERSION) == before)
    report.add(PROOF, "the shop works after the failed migration", *works(target, customer))
    set_version(target, head)
    deploy.app(target, tag=tag)
    images = {image.rsplit(":", 1)[1] for _, image in workloads(target).values()}
    report.add(PROOF, "the next good update repairs it", *(images == {tag} and works(target, customer)[0], ", ".join(images)))


def migration_pod(target: Target, name: str, *command: str) -> dict[str, Any]:
    """The pod of the real Job, with its own name."""
    spec: dict[str, Any] = target.get("job", "migrate")["spec"]["template"]["spec"]
    container = spec["containers"][0] | {"command": list(command)}
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": name, "namespace": NAMESPACE, "labels": {COMPONENT: "migrate"}},
            "spec": spec | {"containers": [container]}}  # fmt: skip


def ended(target: Target, name: str, seconds: float = 180) -> str:
    def phase() -> str:
        return str(target.get("pod", name)["status"].get("phase"))

    wait_until(lambda: phase() in ("Succeeded", "Failed"), seconds)
    return phase()


def prove_two_at_once(target: Target, report: Report, head: str, before: str) -> None:
    """A third session holds the lock for a moment, so that both runs certainly wait at the same time."""
    target.create(migration_pod(target, "proof-down", "alembic", "downgrade", before))
    undone = ended(target, "proof-down") == "Succeeded" and admin(target, VERSION) == before
    holder = ["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}", "-n", NAMESPACE,
              "exec", "postgres-0", "--", "psql", f"--username={OWNER}", "--dbname=eshop", "-c",
              f"select pg_advisory_lock({LOCK_KEY}), pg_sleep({HOLD_SECONDS})"]  # fmt: skip
    names = ("proof-first", "proof-second")
    with subprocess.Popen(holder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        wait_until(lambda: admin(target, "select count(*) from pg_locks where locktype = 'advisory' and granted") != "0", 10, 0.2)
        for name in names:
            target.create(migration_pod(target, name, "alembic", "upgrade", "head"))
        waiting = "select count(*) from pg_locks where locktype = 'advisory' and not granted"
        both = wait_until(lambda: admin(target, waiting) == "2", HOLD_SECONDS, 0.5)
    phases = [ended(target, name) for name in names]
    logs = [target.kubectl("-n", NAMESPACE, "logs", name).stdout for name in names]
    applied = sorted(log.count(f"Running upgrade {before} -> {head}") for log in logs)
    report.add(PROOF, "two migrations wait for the same lock", undone and both)
    report.add(PROOF, "both succeed and only one changes the database",
               phases == ["Succeeded"] * 2 and applied == [0, 1] and admin(target, VERSION) == head,
               f"{phases}, runs that migrated: {sum(applied)}")  # fmt: skip
    target.kubectl("-n", NAMESPACE, "delete", "pod", "proof-down", *names)


def prove_older_image(target: Target, report: Report, customer: Customer, head: str) -> None:
    """The rollback of the guide: the older tag, installed over a database that a later release has migrated."""
    newer = f"{int(head) + 1:04d}"
    set_version(target, newer)
    done = deploy.app(target, check=False)
    line = [entry for entry in job_log(target).splitlines() if f"revision {newer}, newer than this image ({head})" in entry]
    report.add(PROOF, "an older image accepts a newer database and says so", done.returncode == 0 and len(line) == 1,
               line[0][-110:] if line else done.stderr[-200:])  # fmt: skip
    images = {image.rsplit(":", 1)[1] for _, image in workloads(target).values()}
    report.add(PROOF, "the older version runs, the database is unchanged",
               images == {target.image_tag} and admin(target, VERSION) == newer, ", ".join(images))  # fmt: skip
    report.add(PROOF, "the shop works after going back", *works(target, customer))
    set_version(target, head)


def prove(target: Target, report: Report, customer: Customer) -> None:
    before, head = (migration.revision for migration in migrations()[-2:])
    prove_failure(target, report, customer, head, second_tag(target))
    prove_two_at_once(target, report, head, before)
    prove_older_image(target, report, customer, head)
