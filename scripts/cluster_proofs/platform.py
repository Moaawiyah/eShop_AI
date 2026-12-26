"""ARM64 images, rootless PostgreSQL and the `restricted` level (K2, K4), service variables (K1)."""

from __future__ import annotations

import subprocess
from typing import Any

from .core import COMPONENT, NAMESPACE, Report, Target, local_image, wait_until

USERS = {"postgres": 999, "redis": 999, "backend": 10001, "worker": 10001, "frontend": 1000}
MACHINE = {"arm64": "aarch64", "amd64": "x86_64"}
LOCKED = {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}


def workload(component: str) -> str:
    return f"{'statefulset' if component == 'postgres' else 'deployment'}/{component}"


def shell(target: Target, component: str, command: str) -> subprocess.CompletedProcess[str]:
    return target.kubectl("-n", NAMESPACE, "exec", workload(component), "--", "sh", "-c", command, check=False)


def prove_images(target: Target, report: Report) -> None:
    proof = "images"
    arch = target.kubectl("get", "node", target.node, "-o", "jsonpath={.status.nodeInfo.architecture}").stdout
    for component in USERS:
        machine = shell(target, component, "uname -m").stdout.strip()
        report.add(proof, f"{component} runs natively as {arch}", machine == MACHINE[arch], machine)
    pods = target.get("pods")["items"]
    policies = {c["imagePullPolicy"] for pod in pods for c in pod["spec"]["containers"]}
    report.add(proof, "every container uses imagePullPolicy Never", policies == {"Never"}, str(sorted(policies)))
    pulls = [e for e in target.get("events")["items"] if e.get("reason") in ("Pulling", "Pulled")
             and "already present" not in e.get("message", "")]  # fmt: skip
    report.add(proof, "no image was pulled from a registry", not pulls, f"{len(pulls)} pull events")


def prove_users(target: Target, report: Report) -> None:
    proof = "no root"
    for component, uid in USERS.items():
        seen = shell(target, component, "id -u; grep CapEff /proc/1/status; touch /not-allowed 2>/dev/null; echo $?")
        lines = seen.stdout.split("\n")
        ok = lines[0] == str(uid) and lines[1].split()[-1] == "0" * 16 and lines[2] != "0"
        report.add(proof, f"{component} runs as {uid} without capabilities, read-only root", ok, " ".join(lines[:2]))
    refused = target.create(pod("as-root", run_as=0), check=False)
    report.add(proof, "Kubernetes refuses a pod that runs as root",
               refused.returncode != 0 and "restricted" in refused.stderr)  # fmt: skip


def query(target: Target, sql: str) -> str:
    code = ("import os,sys,psycopg; print(psycopg.connect(host='postgres', dbname='eshop', user='eshop_app',"
            "password=os.environ['POSTGRES_PASSWORD']).execute(sys.argv[1]).fetchone()[0])")  # fmt: skip
    return target.python("deployment/backend", code, sql).stdout.strip()


def prove_postgres(target: Target, report: Report) -> None:
    proof = "postgresql"
    version = query(target, "show server_version")
    report.add(proof, "initialized an empty volume and serves the application role", version.startswith("18."), version)
    blocked = shell(target, "postgres", "gosu --version")  # it holds the image's known findings in Go
    report.add(proof, "it started without the root helper gosu, which cannot run in the pod",
               blocked.returncode != 0 and "ermission denied" in blocked.stderr, blocked.stderr.strip()[:120])  # fmt: skip
    role = query(target, "select rolsuper or rolcreatedb or rolcreaterole from pg_roles where rolname=current_user")
    report.add(proof, "the application role has no administration rights", role == "False", role)
    before = query(target, "select count(*) from products")
    uid = target.get("pod", "postgres-0")["metadata"]["uid"]
    report.logs.append(target.kubectl("-n", NAMESPACE, "logs", "postgres-0").stdout)  # of the first start; searched later
    target.kubectl("-n", NAMESPACE, "delete", "pod", "postgres-0", "--wait=true")
    target.kubectl("-n", NAMESPACE, "rollout", "status", "statefulset/postgres", "--timeout=120s")
    renewed = target.get("pod", "postgres-0")["metadata"]["uid"] != uid
    back = wait_until(lambda: query(target, "select count(*) from products") == before, 60)
    report.add(proof, "data survives replacing the pod", renewed and back and before not in ("", "0"), f"{before} products")


def pod(name: str, *, run_as: int = 10001, image: str = "", links: bool = False, **container: Any) -> dict[str, Any]:
    return {
        "apiVersion": "v1", "kind": "Pod",
        "metadata": {"name": name, "namespace": NAMESPACE, "labels": {COMPONENT: "stranger"}},
        "spec": {
            "restartPolicy": "Never", "enableServiceLinks": links, "automountServiceAccountToken": False,
            "securityContext": {"runAsUser": run_as, "runAsNonRoot": run_as != 0,
                                "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": "probe", "image": image or local_image("REDIS_IMAGE"),
                            "imagePullPolicy": "Never", "securityContext": LOCKED,
                            "resources": {"limits": {"memory": "256Mi"}}, **container}],
        },
    }  # fmt: skip


def prove_service_links(target: Target, report: Report) -> None:
    """The Services are called `backend`, `postgres` and `redis`, so Kubernetes would inject
    BACKEND_PORT=tcp://..., which is one of the application's own settings."""
    proof = "service variables"
    load = ("import os; from app.core.settings import get_settings; s = get_settings();"
            "print('port', s.backend_port, s.postgres_port, s.redis_port)")  # fmt: skip
    results = {}
    for links in (True, False):
        name = f"links-{'on' if links else 'off'}"
        target.create(pod(name, image=f"eshop-local/backend:{target.image_tag}", links=links,
                          command=["python", "-c", load]))  # fmt: skip
        phase = "jsonpath={.status.phase}"
        done = lambda n=name: target.kubectl("-n", NAMESPACE, "get", "pod", n, "-o", phase).stdout in ("Succeeded", "Failed")
        wait_until(done, 90)
        state = target.kubectl("-n", NAMESPACE, "get", "pod", name, "-o", phase).stdout
        results[links] = (state, target.kubectl("-n", NAMESPACE, "logs", name).stdout)
    on, off = results[True], results[False]
    names = [n for n in ("backend_port", "postgres_port", "redis_port") if n in on[1]]
    report.add(proof, "with service links the application refuses its settings", on[0] == "Failed" and len(names) == 3,
               f"{on[0]}: {', '.join(names)}")  # fmt: skip
    report.add(proof, "with enableServiceLinks: false it starts", off[0] == "Succeeded", off[1].strip())
    injected = [f"{component}:{line.split('=')[0]}" for component in USERS
                for line in shell(target, component, "env").stdout.splitlines() if "=tcp://" in line
                and not line.startswith("KUBERNETES_")]  # fmt: skip
    report.add(proof, "no running pod has an injected service variable", not injected, ", ".join(injected))
