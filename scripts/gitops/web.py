"""The web page of Argo CD: runs only while this command runs, and only on 127.0.0.1."""

from __future__ import annotations

import base64
import shutil
import subprocess

from cluster_proofs.core import Target

from .applications import NAMESPACE

CLIPBOARDS = (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"])
SECRET = "argocd-initial-admin-secret"


def copy_password(target: Target) -> str:
    """Puts the password into the clipboard. It is never printed, not even when that fails."""
    tool = next((command for command in CLIPBOARDS if shutil.which(command[0])), None)
    data = target.get("secret", SECRET, namespace=NAMESPACE)["data"]["password"]
    if not tool:
        return f"no clipboard tool found; the password is in the Secret {SECRET}, namespace {NAMESPACE}"
    subprocess.run(tool, input=base64.b64decode(data), check=True)
    return "the password is in the clipboard"


def serve(target: Target, port: int) -> None:
    deployment = "deployment/argocd-server"
    try:
        target.kubectl("-n", NAMESPACE, "scale", deployment, "--replicas=1")
        target.kubectl("-n", NAMESPACE, "rollout", "status", deployment, "--timeout=180s")
        print(f"==> http://127.0.0.1:{port}  user admin; {copy_password(target)}. Ctrl+C ends it.", flush=True)
        subprocess.run(["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}",
                        "-n", NAMESPACE, "port-forward", "--address=127.0.0.1", deployment, f"{port}:8080"],
                       check=False, stdout=subprocess.DEVNULL)  # fmt: skip
    except KeyboardInterrupt:
        pass
    finally:
        target.kubectl("-n", NAMESPACE, "scale", deployment, "--replicas=0")
        print("==> Web page stopped")
