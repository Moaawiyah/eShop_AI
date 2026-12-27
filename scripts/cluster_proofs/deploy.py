"""Installs the real Helm charts and the real Secrets script in the throwaway namespace, in the order of
docs/DEVELOPMENT.md section 7.4: Secrets, `eshop-data`, `eshop-app` (which starts with the migration)."""

from __future__ import annotations

import base64
import gzip
import os
import subprocess
import sys
import time
from typing import Any

from cluster_secrets import HOLDERS

from .core import MANIFESTS, NAMESPACE, OUTSIDE, REPO, Report, Target
from .pods import helpers

CHARTS = REPO / "deployment" / "helm"


def secrets_command(target: Target, *args: str) -> tuple[list[str], dict[str, str]]:
    command = [sys.executable, "-u", str(REPO / "scripts" / "cluster_secrets.py"),
               "--context", f"kind-{target.cluster}", "--namespace", NAMESPACE, *args]  # fmt: skip
    return command, {**os.environ, "KUBECONFIG": str(target.state / "kubeconfig")}


def secrets(target: Target, *args: str) -> subprocess.CompletedProcess[str]:
    command, environment = secrets_command(target, *args)
    return subprocess.run(command, env=environment, capture_output=True, text=True, timeout=900, check=False)


def secret_values(target: Target) -> dict[str, dict[str, str]]:
    """Secret -> variable -> value, for the search for leaks. They stay in this process."""
    found = {item["metadata"]["name"]: item.get("data", {}) for item in target.get("secrets")["items"]}
    return {name: {key: base64.b64decode(value).decode() for key, value in found[name].items()} for name in HOLDERS}


def remove(target: Target) -> None:
    """Deletes only the two proof namespaces (and with them every object in them). The workloads go first:
    with running pods, Kubernetes looks at a namespace again only after their whole grace period."""
    for namespace in (NAMESPACE, OUTSIDE):
        target.kubectl("-n", namespace, "delete", "deployment,statefulset,job,pod", "--all", "--wait=true")
    target.kubectl("delete", "namespace", NAMESPACE, OUTSIDE, "--ignore-not-found", "--wait=true", timeout=300)


def finished(item: dict[str, Any]) -> bool:
    """A Job or pod that will never run again, such as the migration that `helm uninstall` leaves behind."""
    status = item.get("status", {})
    ended = any(c["type"] in ("Complete", "Failed") and c["status"] == "True" for c in status.get("conditions", []))
    return (item["kind"] == "Job" and ended) or (item["kind"] == "Pod" and status.get("phase") in ("Succeeded", "Failed"))


def require_no_shop(target: Target) -> None:
    """The proofs take the storefront port, load the node and cause outages: not beside the real application."""
    kinds = "deployments,statefulsets,daemonsets,cronjobs,jobs,pods"
    found = [f"{item['kind']}/{item['metadata']['name']}" for item in target.get(kinds, namespace="eshop")["items"] if not finished(item)]
    found += target.kubectl("-n", "eshop", "get", "service", "frontend", "--ignore-not-found", "-o", "name").stdout.split()
    if found:
        raise SystemExit(f"the namespace `eshop` is in use ({', '.join(found[:4])}{', ...' if found[4:] else ''}). "
                         "Remove the application first: docs/DEVELOPMENT.md section 7.4, `Before the proofs`")  # fmt: skip


def data(target: Target) -> None:
    target.helm("upgrade", "--install", "eshop-data", str(CHARTS / "eshop-data"), "--wait", "--timeout", "5m")


def app_arguments(target: Target, *args: str, tag: str = "") -> list[str]:
    return ["upgrade", "--install", "eshop-app", str(CHARTS / "eshop-app"), "--wait", "--timeout", "15m",
            "--values", str(CHARTS / "eshop-app" / "values-local.yaml"),
            "--set", f"publicOrigin={target.origin}", "--set-string", f"image.tag={tag or target.image_tag}", *args]  # fmt: skip


def app(target: Target, *args: str, tag: str = "", check: bool = True) -> subprocess.CompletedProcess[str]:
    return target.helm(*app_arguments(target, *args, tag=tag), check=check)


def releases(target: Target) -> dict[str, str]:
    """What Helm stores about every revision (values, manifests, notes), readable: Secret name -> JSON."""
    stored = {i["metadata"]["name"]: i for i in target.get("secrets")["items"] if i["type"] == "helm.sh/release.v1"}
    return {name: gzip.decompress(base64.b64decode(base64.b64decode(item["data"]["release"]))).decode()
            for name, item in stored.items()}  # fmt: skip


def seed(target: Target) -> None:
    target.kubectl("-n", NAMESPACE, "exec", "deployment/backend", "--", "python", "-m", "app.seed", "demo")


def install(target: Target, report: Report) -> None:
    require_no_shop(target)
    target.kubectl("apply", "-f", str(MANIFESTS / "namespaces.yaml"))
    started = time.monotonic()
    created = secrets(target)
    if created.returncode != 0:
        raise RuntimeError(f"the Secrets script failed: {created.stderr[-400:]}")
    data(target)
    app(target)
    seed(target)
    report.measurements["install_seconds"] = round(time.monotonic() - started, 1)


def add_helpers(target: Target) -> None:
    for manifest in helpers(target.image_tag):
        target.create(manifest)
    for namespace in (NAMESPACE, OUTSIDE):
        target.kubectl("-n", namespace, "wait", "--for=condition=Ready", "pod", "--timeout=120s",
                       "--field-selector=status.phase!=Succeeded", "--all")  # fmt: skip
