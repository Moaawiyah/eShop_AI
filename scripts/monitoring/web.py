"""The web pages of the monitoring: only while this command runs, and only on 127.0.0.1."""

from __future__ import annotations

import base64
import shutil
import socket
import subprocess
import time

from cluster_proofs.core import Target
from gitops.source import Refused
from gitops.web import CLIPBOARDS

from . import stack
from .manifests import NAMESPACE

SECRET = "grafana-secrets"
# Program -> port on this computer, port in the pod. 3000 is left to the storefront in development.
PAGES = {"grafana": (3001, 3000), "prometheus": (9090, 9090), "alertmanager": (9093, 9093), "jaeger": (16686, 16686)}


def copy_password(target: Target) -> str:
    """Puts the password into the clipboard. It is never printed, not even when that fails."""
    tool = next((command for command in CLIPBOARDS if shutil.which(command[0])), None)
    if not tool:
        return f"no clipboard tool found; the password is in the Secret {SECRET}, namespace {NAMESPACE}"
    data = target.get("secret", SECRET, namespace=NAMESPACE)["data"]["GF_SECURITY_ADMIN_PASSWORD"]
    subprocess.run(tool, input=base64.b64decode(data), check=True)
    return "the password is in the clipboard"


def free(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.1", port)) != 0


def forward(target: Target, name: str) -> list[str]:
    here, there = PAGES[name]
    return ["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}", "-n", NAMESPACE,
            "port-forward", "--address=127.0.0.1", f"deployment/{name}", f"{here}:{there}"]  # fmt: skip


def serve(target: Target) -> None:
    names = [name for name in PAGES if stack.exists(target, name)]
    if "grafana" not in names:
        raise Refused("the monitoring is not installed: scripts/cluster.sh monitoring up")
    if taken := [str(PAGES[name][0]) for name in names if not free(PAGES[name][0])]:
        raise Refused(f"port {', '.join(taken)} on 127.0.0.1 is in use")
    running = []
    try:
        for name in names:
            running.append(subprocess.Popen(forward(target, name), stdout=subprocess.DEVNULL))
            print(f"==> {name}: http://127.0.0.1:{PAGES[name][0]}", flush=True)
        print(f"==> Grafana: user admin; {copy_password(target)}. Ctrl+C ends all pages.", flush=True)
        while all(process.poll() is None for process in running):
            time.sleep(1)
        raise Refused("a connection ended, probably because its pod was replaced: start this command again")
    except KeyboardInterrupt:
        pass
    finally:
        for process in running:
            process.terminate()
        print("==> Web pages stopped")
