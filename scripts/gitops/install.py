"""Installing and removing Argo CD itself: the pinned manifest with the changes of deployment/argocd/install."""

from __future__ import annotations

import hashlib
import secrets
import shutil
import subprocess
import tempfile
from ipaddress import ip_address
from pathlib import Path

from cluster_proofs.core import REPO, Target, local_image, pins, wait_until
from cluster_secrets import HOLDERS

from . import images
from .applications import APPLICATIONS, FOLDER, NAMESPACE, exists, live
from .source import LOCAL_REPOSITORY, Refused, Source, checked

RUNNING = ("deployment/argocd-redis", "deployment/argocd-repo-server", "statefulset/argocd-application-controller")
API_SERVER = "192.0.2.1/32"  # stands in network-policies.yaml for an address that only the cluster knows
MANIFEST = "https://raw.githubusercontent.com/argoproj/argo-cd/{commit}/manifests/install.yaml"


def upstream(cache: Path) -> Path:
    """The official manifest, downloaded once. Its checksum is checked every time."""
    pin = pins()
    file = cache / f"argocd-{pin['ARGOCD_VERSION']}.yaml"
    if not file.is_file():
        cache.mkdir(parents=True, exist_ok=True)
        url = MANIFEST.format(commit=pin["ARGOCD_COMMIT"])
        subprocess.run(["curl", "-fsSL", "--retry", "3", "--proto", "=https", "--proto-redir", "=https",
                        "-o", str(file), url], check=True)  # fmt: skip
    if hashlib.sha256(file.read_bytes()).hexdigest() != pin["ARGOCD_MANIFEST_SHA256"]:
        file.unlink()
        raise Refused("checksum mismatch of the Argo CD manifest: nothing installed")
    return file


def manifests(cache: Path, folder: Path = FOLDER / "install") -> str:
    with tempfile.TemporaryDirectory() as temporary:
        build = Path(temporary) / "install"
        shutil.copytree(folder, build)
        shutil.copy(upstream(cache), build / "upstream" / "install.yaml")
        return subprocess.run(["kubectl", "kustomize", str(build)], capture_output=True, text=True, check=True).stdout


def with_api_server(target: Target, text: str) -> str:
    """The manifests with the address of this API server, also for scripts/monitoring."""
    subsets = target.get("endpointslices", "-l", "kubernetes.io/service-name=kubernetes", namespace="default")["items"]
    addresses = {address for item in subsets for endpoint in item["endpoints"] for address in endpoint["addresses"]}
    if len(addresses) != 1 or text.count(API_SERVER) != 1:
        raise Refused("the address of the Kubernetes API is not clear: nothing installed")
    return text.replace(API_SERVER, f"{ip_address(addresses.pop())}/32")


def fitted(target: Target) -> str:
    return with_api_server(target, manifests(target.state))


def check_ready(target: Target) -> None:
    """Everything Argo CD cannot bring by itself. Nothing is changed before this passes."""
    images.require(target, [local_image(key) for key in ("ARGOCD_IMAGE", "REDIS_IMAGE")],
                   "Load them first: scripts/cluster.sh images")  # fmt: skip
    found = target.kubectl("-n", "eshop", "get", "secrets", "-o", "name").stdout.split()
    if missing := [name for name in HOLDERS if f"secret/{name}" not in found]:
        raise Refused(f"these Secrets are missing: {', '.join(missing)}. Create them: scripts/cluster.sh secrets")


def apply(target: Target, manifest: str) -> None:
    """Server side: one of the definitions is too large for the annotation that a normal `apply` writes. It also leaves alone
    what Argo CD wrote into its own Secret."""
    target.kubectl("apply", "--server-side", "--force-conflicts", "--field-manager=eshop-cluster", "-f", "-", stdin=manifest)


def prepare(target: Target) -> None:
    """The namespace and the password of Redis, which is created once."""
    apply(target, (FOLDER / "install" / "namespace.yaml").read_text(encoding="utf-8"))
    name = "argocd-redis"
    if not target.kubectl("-n", NAMESPACE, "get", "secret", name, "--ignore-not-found", "-o", "name").stdout:
        target.create({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": NAMESPACE},
                       "stringData": {"auth": secrets.token_hex(24)}})  # fmt: skip


def apply_all(target: Target) -> None:
    """All objects of Argo CD. Returns when Kubernetes knows its new kinds."""
    apply(target, fitted(target))
    wait = ("wait", "--for=condition=Established", "--timeout=10s", "crd/applications.argoproj.io", "crd/appprojects.argoproj.io")
    # kubectl fails at once while a new definition has no status at all.
    if not wait_until(lambda: target.kubectl(*wait, check=False).returncode == 0, 60):
        raise Refused("Kubernetes does not accept the definitions of Argo CD: kubectl get crd")


def wait_until_running(target: Target) -> None:
    for workload in RUNNING:
        target.kubectl("-n", NAMESPACE, "rollout", "status", workload, "--timeout=180s")


def offer_local(target: Target, source: Source) -> None:
    """Copies one commit with its history into the Git server of the cluster, or removes that server."""
    file = str(FOLDER / "local-source.yaml")
    if source.url != LOCAL_REPOSITORY:
        target.kubectl("delete", "-f", file, "--ignore-not-found")
        return
    target.kubectl("apply", "-f", file)
    target.kubectl("-n", NAMESPACE, "wait", "--for=condition=Ready", "pod/git-source", "--timeout=60s")
    send(target, source.commit)


def send(target: Target, commit: str, repository: Path = REPO) -> None:
    """Replaces the branch `local` in the Git server of the cluster, also with an older or unrelated commit."""
    receive = ("cat >/tmp/bundle && git --git-dir=/srv/git/eshop.git fetch --quiet /tmp/bundle "
               "+refs/eshop/local:refs/heads/local && rm /tmp/bundle")  # fmt: skip
    kubectl = ["kubectl", f"--kubeconfig={target.state / 'kubeconfig'}", f"--context=kind-{target.cluster}",
               "-n", NAMESPACE, "exec", "-i", "git-source", "--", "sh", "-c", receive]  # fmt: skip
    subprocess.run(["git", "update-ref", "refs/eshop/local", checked(commit)], cwd=repository, check=True)
    try:  # a bundle needs a name for what it holds
        with tempfile.TemporaryFile() as bundle:
            subprocess.run(
                ["git", "bundle", "create", "--quiet", "-", "refs/eshop/local"], cwd=repository, stdout=bundle, check=True
            )
            bundle.seek(0)
            subprocess.run(kubectl, stdin=bundle, check=True, timeout=120)
    finally:
        subprocess.run(["git", "update-ref", "-d", "refs/eshop/local"], cwd=repository, check=True)


def uninstall(target: Target) -> None:
    """Removes Argo CD and leaves the application running: the Applications go first, and without a cascade."""
    if target.kubectl("get", "crd", "applications.argoproj.io", "--ignore-not-found", "-o", "name").stdout:
        for name in APPLICATIONS:
            if exists(target, name) and live(target, name)["metadata"].get("finalizers"):
                raise Refused(f"{name} has a finalizer, so deleting it would delete the application. Remove the finalizer first")
        for name in APPLICATIONS:
            target.kubectl("-n", NAMESPACE, "delete", "application", name, "--cascade=orphan", "--ignore-not-found")
    text = manifests(target.state)
    target.kubectl("delete", "--ignore-not-found", "-f", "-", stdin=text, timeout=400)
