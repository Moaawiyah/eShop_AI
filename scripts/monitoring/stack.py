"""Installing, removing and asking the monitoring stack. Everything goes through kubectl with the rights of the operator:
Argo CD would need rights in more namespaces, and those may not grow (docs/MONITORING.md)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any
from urllib.parse import quote

from cluster_proofs.core import REPO, Target, wait_until
from gitops.install import with_api_server
from gitops.source import Refused

from . import manifests
from .manifests import APPLICATION, NAMESPACE, PART

HEARTBEAT = "AlertingHeartbeat"
CRASHED, TRIES = 139, 15  # 128 + SIGSEGV
OWNER = "--field-manager=eshop-monitoring"
MAIN = ("prometheus", "alertmanager", "kube-state-metrics", "grafana")
TRACING = ("otel-collector", "jaeger")


def apply(target: Target, *, tracing: bool = False, application: str = APPLICATION) -> None:
    """Server-side: the dashboards are too large for the annotation that a normal apply writes. Then the settings of
    earlier versions are removed; each version of a ConfigMap has its own name."""
    text = manifests.text(tracing=tracing, application=application)
    if not tracing:
        text = with_api_server(target, text)
    target.kubectl("apply", "--server-side", "--force-conflicts", OWNER, "-f", "-", stdin=text)
    for name in TRACING if tracing else MAIN:
        target.kubectl("-n", NAMESPACE, "rollout", "status", f"deployment/{name}", "--timeout=240s", timeout=260)
    current = {d["metadata"]["name"] for d in manifests.parse(text) if d["kind"] == "ConfigMap"}
    families = {name.rsplit("-", 1)[0] for name in current}
    for item in target.get("configmaps", "-l", PART, namespace=NAMESPACE)["items"]:
        name = item["metadata"]["name"]
        if name not in current and name.rsplit("-", 1)[0] in families:
            target.kubectl("-n", NAMESPACE, "delete", "configmap", name)


def secrets(target: Target) -> None:
    command = [sys.executable, str(REPO / "scripts" / "cluster_secrets.py"), "--context", f"kind-{target.cluster}",
               "--namespace", NAMESPACE]  # fmt: skip
    if subprocess.run(command, env={**os.environ, "KUBECONFIG": str(target.state / "kubeconfig")}, check=False).returncode:
        raise Refused("the password for Grafana could not be created")


def up(target: Target, application: str = APPLICATION) -> None:
    if not target.kubectl("get", "namespace", application, "--ignore-not-found", "-o", "name").stdout:
        raise Refused(f"the namespace {application} does not exist: run scripts/cluster.sh deploy first")
    namespace = str(manifests.FOLDER / "kubernetes" / "namespace.yaml")
    target.kubectl("apply", "--server-side", "--force-conflicts", OWNER, "-f", namespace)
    secrets(target)
    apply(target, application=application)
    if not wait_until(lambda: HEARTBEAT in {a["labels"]["alertname"] for a in alerts(target)}, 90, 3):
        raise Refused("the pods run, but the alert that always fires does not reach Alertmanager")


def down(target: Target) -> None:
    """The namespace with all collected data, and the two rights outside of it."""
    target.kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found", "--wait=true", timeout=300)
    target.kubectl("delete", "role,rolebinding", "-A", "-l", PART, "--ignore-not-found")


def exists(target: Target, deployment: str) -> bool:
    return bool(target.kubectl("-n", NAMESPACE, "get", "deployment", deployment, "--ignore-not-found", "-o", "name").stdout)


def fetch(target: Target, deployment: str, url: str) -> str:
    """An answer, read from inside a pod of the monitoring; empty when there is none. The `wget` of these images (BusyBox) crashes now and
    then on an answer that comes in pieces: 7 to 53 of 60 times on 2026-12-28, never on a short one. Only such a crash is repeated:
    it says nothing about the program that was asked."""
    for _ in range(TRIES):
        run = target.kubectl("-n", NAMESPACE, "exec", f"deployment/{deployment}", "--", "wget", "-qO-", "-T", "10", url, check=False)
        if run.returncode != CRASHED:
            break
    return str(run.stdout) if run.returncode == 0 else ""


def ask(target: Target, deployment: str, url: str) -> Any:
    """One question to a program, from inside its own pod: no network rule and no open port is needed."""
    try:
        return json.loads(fetch(target, deployment, url))
    except ValueError:
        raise Refused(f"{deployment} does not answer: kubectl -n {NAMESPACE} get pods") from None


def query(target: Target, expression: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = ask(target, "prometheus", f"http://127.0.0.1:9090/api/v1/query?query={quote(expression)}")["data"]["result"]
    return found


def alerts(target: Target) -> list[dict[str, Any]]:
    """What Alertmanager knows, also what it left out of the mails."""
    try:
        found: list[dict[str, Any]] = ask(target, "alertmanager", "http://127.0.0.1:9093/api/v2/alerts")
    except Refused:
        return []
    return found


def problems(target: Target) -> list[str]:
    """Why alerting does not work. An alert about the shop is no problem of the monitoring."""
    found = [f"{name}: not installed" for name in MAIN if not exists(target, name)]
    if found:
        return found
    try:
        silent = [r["metric"]["job"] for r in query(target, "up == 0")]
    except Refused as error:
        return [str(error)]
    found += [f"no metrics from {job}" for job in silent]
    if HEARTBEAT not in {alert["labels"]["alertname"] for alert in alerts(target)}:
        found.append(f"{HEARTBEAT} is missing in Alertmanager: alerts would not arrive")
    return found


def describe(target: Target) -> list[str]:
    """The alerts that fire now, without the heartbeat."""
    lines = []
    for alert in alerts(target):
        labels = {k: v for k, v in alert["labels"].items() if k not in ("alertname", "severity", "instance")}
        if alert["labels"]["alertname"] != HEARTBEAT:
            silent = " (left out of the mails: an effect of another alert)" if alert["status"]["inhibitedBy"] else ""
            lines.append(f"{alert['labels']['severity']}: {alert['labels']['alertname']} {labels or ''}{silent}")
    return sorted(lines)
