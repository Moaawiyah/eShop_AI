"""The recovery steps of docs/DEVELOPMENT.md section 7.4, done exactly as they are written there."""

from __future__ import annotations

import json
import subprocess
import time

from cluster_secrets import HOLDERS

from . import deploy, media
from .browser import Customer
from .core import NAMESPACE, Report, Target, wait_until
from .platform import query
from .rotation import staff_sign_in, works
from .security import prove_mfa

PROOF = "recovery"
POSTGRES = "statefulset/postgres"
# As soon as the temporary server of the first start answers, all processes but the entrypoint are killed, which
# then ends too. The volume is filled by now, the roles are not there yet.
KILL = "until psql -At --username=postgres -c 'select 1' >/dev/null 2>&1; do sleep 0.01; done; kill -9 -1"
ROLE = "select count(*) from pg_roles where rolname = 'eshop_migrator'"


def ready(target: Target, name: str) -> bool:
    status = target.get("deployment", name)["status"]
    return bool(status.get("readyReplicas") == 1)


def prove_failed_update(target: Target, report: Report, customer: Customer) -> None:
    """New pods that never start. The migration is left out here: it would fail first and stop the update."""
    changed = ("--no-hooks", "--timeout", "30s", "--set", "features.assistant=false")
    failed = deploy.app(target, *changed, tag="0" * 12, check=False)
    report.add(PROOF, "an update with a missing image is reported as failed", failed.returncode != 0)
    report.add(PROOF, "the shop keeps running on the old version", *works(target, customer))
    old = [p for p in target.get("pods", "-l", "app.kubernetes.io/component=backend")["items"]
           if p["spec"]["containers"][0]["image"].endswith(target.image_tag)]  # fmt: skip
    target.kubectl("-n", NAMESPACE, "delete", "pod", old[0]["metadata"]["name"], "--wait=true")
    wait_until(lambda: ready(target, "backend"), 90)
    flags = target.kubectl("-n", NAMESPACE, "get", "pods", "-l", "app.kubernetes.io/component=backend", "-o", "json").stdout
    env = [{e["name"]: e["value"] for e in p["spec"]["containers"][0]["env"]} for p in json.loads(flags)["items"]
           if p["spec"]["containers"][0]["image"].endswith(target.image_tag)]  # fmt: skip
    kept = len(env) == 1 and env[0]["FEATURE_AI_ASSISTANT"] == "true"
    report.add(PROOF, "a restarted pod of the old version keeps its settings", kept)
    report.add(PROOF, "and the shop still works", *works(target, customer))
    deploy.app(target)
    report.add(PROOF, "the next good update repairs it", *works(target, customer))


def prove_unreachable_database(target: Target, report: Report, customer: Customer) -> None:
    """A new pod that never reaches its database must get no visitors, although it answers its liveness check."""
    old = {pod["metadata"]["name"] for pod in target.get("pods", "-l", "app.kubernetes.io/component=backend")["items"]}
    failed = deploy.app(target, "--no-hooks", "--timeout", "45s", "--set", "hosts.postgres=redis", check=False)
    pods = target.get("pods", "-l", "app.kubernetes.io/component=backend")["items"]
    serving = {pod["metadata"]["name"] for pod in pods if pod["status"]["containerStatuses"][0]["ready"]}
    report.add(PROOF, "a new backend that never reaches the database gets no visitors",
               failed.returncode != 0 and len(pods) == 2 and serving <= old and len(serving) == 1)  # fmt: skip
    report.add(PROOF, "the shop keeps running on the old backend", *works(target, customer))
    deploy.app(target)


def prove_automatic_return(target: Target, report: Report, customer: Customer) -> None:
    """The same failure with `--rollback-on-failure`: Helm itself goes back, so the worker is not left stopped."""
    started = time.monotonic()
    failed = deploy.app(target, "--no-hooks", "--rollback-on-failure", "--timeout", "60s", tag="0" * 12, check=False)
    seconds = time.monotonic() - started
    back = failed.returncode != 0 and all(ready(target, name) for name in ("backend", "worker", "frontend"))
    report.add(PROOF, "with --rollback-on-failure the update is reported as failed and the worker runs again", back, f"after {seconds:.0f} s")
    report.add(PROOF, "the shop works after the automatic return", *works(target, customer))


def revisions(target: Target) -> list[str]:
    """Status of every stored revision of `eshop-app`, oldest first."""
    stored = [i["metadata"]["labels"] for i in target.get("secrets")["items"] if i["type"] == "helm.sh/release.v1"]
    own = sorted((int(label["version"]), label["status"]) for label in stored if label["name"] == "eshop-app")
    return [status for _, status in own]


def error_lines(text: str) -> str:
    """Helm also writes notes about the symbolic links of the charts to its error output."""
    return " ".join(line for line in text.splitlines() if not line.startswith("level="))[-160:]


def prove_killed_helm(target: Target, report: Report, customer: Customer) -> None:
    """Helm is killed in the middle of an update, so nobody marks the revision as failed."""
    command = target.helm_command(*deploy.app_arguments(target, "--set", "features.assistant=false"))
    with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as run:
        begun = wait_until(lambda: revisions(target)[-1] == "pending-upgrade", 30, 0.2)
        run.kill()
    refused = deploy.app(target, check=False)
    report.add(PROOF, "after Helm was killed the next update is refused", begun and refused.returncode != 0
               and "another operation" in refused.stderr, error_lines(refused.stderr))  # fmt: skip
    back = target.helm("rollback", "eshop-app", "--wait", "--timeout", "5m", check=False)
    history = revisions(target)  # the killed revision keeps its status; only the newest one counts for Helm
    report.add(PROOF, "helm rollback repairs it", back.returncode == 0 and history[-1] == "deployed",
               f"last revisions: {', '.join(history[-3:])} {error_lines(back.stderr)}")  # fmt: skip
    report.add(PROOF, "the shop works after the rollback", *works(target, customer))
    again = deploy.app(target, check=False)
    report.add(PROOF, "and the next update works", again.returncode == 0 and works(target, customer)[0], error_lines(again.stderr))


def prove_lost_secrets(target: Target, report: Report, customer: Customer, staff: tuple[str, str]) -> None:
    names = list(HOLDERS)
    for lost, group in ((["backend-secrets"], "keys"), (names, "all")):
        label = lost[0] if len(lost) == 1 else "all Secrets"
        target.kubectl("-n", NAMESPACE, "delete", "secret", *lost)
        refused = deploy.secrets(target)
        left = [i["metadata"]["name"] for i in target.get("secrets")["items"] if i["metadata"]["name"] in names]
        report.add(PROOF, f"{label} lost: the script changes nothing and names the command",
                   refused.returncode == 1 and f"--rotate {group}" in refused.stderr and len(left) == len(names) - len(lost),
                   refused.stderr.strip()[-160:])  # fmt: skip
        repaired = deploy.secrets(target, "--rotate", group)
        report.add(PROOF, f"{label} lost: --rotate {group} repairs it", repaired.returncode == 0, repaired.stderr[-200:])
        report.add(PROOF, f"{label} lost: the shop works again", *works(target, customer))
        report.private |= {value for data in deploy.secret_values(target).values() for value in data.values() if len(value) >= 32}
    status = staff_sign_in(target, *staff)
    report.add(PROOF, "the old second factor is lost, as documented", status not in (200, 429), f"HTTP {status}")
    prove_mfa(target, report, "admin2@example.test")


def prove_uninstall(target: Target, report: Report, customer: Customer) -> None:
    key, _ = media.write(target)
    assert key, "the worker could not write the test image"
    image, products = media.served(target, key), query(target, "select count(*) from products")
    target.helm("uninstall", "eshop-app", "--wait")
    left = target.kubectl("-n", NAMESPACE, "get", "job,persistentvolumeclaim", "-o", "name").stdout.split()
    report.add(PROOF, "uninstalling leaves the migrate Job and both volumes", sorted(left) == [
        "job.batch/migrate", "persistentvolumeclaim/data-postgres-0", "persistentvolumeclaim/media"], ", ".join(left))  # fmt: skip
    target.kubectl("-n", NAMESPACE, "delete", "job", "migrate")
    deploy.app(target)
    # The pods are ready, but the node opens the new storefront port a moment later.
    started = time.monotonic()
    opened = wait_until(lambda: media.served(target, key) == image, 30)
    seconds = round(time.monotonic() - started, 1)
    same = opened and query(target, "select count(*) from products") == products
    report.add(PROOF, "installing again finds products and images", same, f"{products} products, port open after {seconds} s")
    report.add(PROOF, "the shop works after installing again", *works(target, customer))


def interrupt_first_start(target: Target) -> bool:
    """True when the first start ended after the volume was filled but before the roles existed."""
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=0")
    target.kubectl("-n", NAMESPACE, "wait", "--for=delete", "pod/postgres-0", "--timeout=90s")
    target.kubectl("-n", NAMESPACE, "delete", "pvc", "data-postgres-0")
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=1")
    inside = ("-n", NAMESPACE, "exec", "postgres-0", "--")
    deadline = time.monotonic() + 90
    while "running" not in target.get("pod", "postgres-0")["status"].get("containerStatuses", [{}])[0].get("state", {}):
        if time.monotonic() > deadline:
            return False
    target.kubectl(*inside, "sh", "-c", KILL, check=False)
    wait_until(lambda: target.get("pod", "postgres-0")["status"]["containerStatuses"][0]["restartCount"] > 0, 30)
    target.kubectl("-n", NAMESPACE, "rollout", "status", POSTGRES, "--timeout=120s", check=False)
    found = target.kubectl(*inside, "psql", "-At", "--username=postgres", "-c", ROLE, check=False)
    return found.stdout.strip() == "0"


def prove_interrupted_first_start(target: Target, report: Report) -> None:
    """Last, because it deletes the database."""
    broken = any(interrupt_first_start(target) for _ in range(5))
    if not report.add(PROOF, "a first start of PostgreSQL was interrupted before the roles existed", broken):
        return
    failed = deploy.app(target, "--timeout", "60s", check=False)
    log = target.kubectl("-n", NAMESPACE, "logs", "job/migrate", check=False).stdout
    reasons = [line for line in log.splitlines() if "eshop_migrator" in line or "refused the migration role" in line]
    report.add(PROOF, "the migration fails and says why", failed.returncode != 0 and bool(reasons),
               reasons[-1][-160:] if reasons else "no reason in the log")  # fmt: skip
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=0")
    target.kubectl("-n", NAMESPACE, "delete", "pvc", "data-postgres-0")
    target.kubectl("-n", NAMESPACE, "scale", POSTGRES, "--replicas=1")
    target.kubectl("-n", NAMESPACE, "rollout", "status", POSTGRES, "--timeout=120s")
    deploy.app(target)
    deploy.seed(target)
    report.add(PROOF, "the documented steps repair it", *works(target, Customer(target, report)))


def prove(target: Target, report: Report, customer: Customer, staff: tuple[str, str]) -> None:
    prove_failed_update(target, report, customer)
    prove_unreachable_database(target, report, customer)
    prove_automatic_return(target, report, customer)
    prove_killed_helm(target, report, customer)
    prove_uninstall(target, report, customer)
    prove_lost_secrets(target, report, customer, staff)
