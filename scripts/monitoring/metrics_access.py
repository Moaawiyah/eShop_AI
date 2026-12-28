"""Live proof for the three metrics Services in the real cluster (conditions 2 to 5 and 9 of the owner, docs/SECURITY.md 16.1): what
Argo CD may do with them, asked with its own account, and who can connect. Requests for changes are dry runs; the three pods
of this proof and one network rule in `monitoring` are removed at the end."""

from __future__ import annotations

import json
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager

from chart_checks import services
from chart_checks.rules import COMPONENT
from cluster_proofs.core import Report, Target
from cluster_proofs.lifecycle import docker
from cluster_proofs.network import BACKEND, FRONTEND, WATCHDOG, WORKER, Path, probe
from cluster_proofs.pods import LISTENER, pod
from gitops import admission, admission_cases
from gitops.proofs.limits import send
from gitops.proofs.rights import account
from gitops.rules_access import CONTROLLER

from .manifests import NAMESPACE as MONITORING

RIGHTS, CONNECTIONS = "metrics Services: rights", "metrics Services: connections"
SHOP, OUTSIDE = "eshop", "eshop-metrics-proofs"
VERBS = {"get": True, "list": True, "watch": True, "create": True, "patch": True,  # patch is how Argo CD changes a Service
         "update": False, "delete": False, "deletecollection": False}  # fmt: skip
ARGOCD = account(CONTROLLER)
FROM_OUTSIDE = """
import socket, sys
for port in map(int, sys.argv[2:]):
    try:
        socket.create_connection((sys.argv[1], port), 3).close(); print(port, "open")
    except OSError as error:
        print(port, type(error).__name__)
"""


def create(target: Target, manifest: admission.Object) -> tuple[bool, str]:
    """A name that exists is refused only after rights and rules have agreed."""
    run = target.kubectl("create", "--dry-run=server", "-f", "-", ARGOCD, stdin=json.dumps(manifest), check=False)
    return run.returncode == 0 or "(AlreadyExists)" in run.stderr, run.stderr.strip()


def prove_rights(target: Target, report: Report) -> None:
    for verb, wanted in VERBS.items():
        run = target.kubectl("-n", SHOP, "auth", "can-i", verb, "services", ARGOCD, check=False)
        report.add(RIGHTS, f"Argo CD {'may' if wanted else 'may not'} {verb} Services", run.stdout.split()[:1] == ["yes" if wanted else "no"])
    for name in services.metrics():
        approved = admission.service(name)
        for word, (good, text) in (("create", create(target, approved)), ("patch", send(target, approved, ARGOCD))):
            report.add(RIGHTS, f"{word} {name} as approved: accepted", good, "" if good else text[-160:])
        run = target.kubectl("-n", SHOP, "delete", "service", name, "--dry-run=server", ARGOCD, check=False)
        report.add(RIGHTS, f"delete {name}: refused", run.returncode != 0 and "(Forbidden)" in run.stderr, run.stderr.strip()[-120:])
        for space in ("default", "argocd", MONITORING, "kube-system"):
            good, text = create(target, approved | {"metadata": {"name": name, "namespace": space}})
            report.add(RIGHTS, f"create {name} in {space}: refused", not good and "cannot create resource" in text, text[-120:])
        spec = target.get("service", name, namespace=SHOP)["spec"]
        outside = [key for key in ("externalIPs", "externalName", "loadBalancerIP") if spec.get(key)]
        good = spec["type"] == "ClusterIP" and not outside and not any("nodePort" in p for p in spec["ports"])
        report.add(RIGHTS, f"{name} exists only inside the cluster", good, spec["type"])
    rule = f"eshop admission {admission.revision(admission.text())}:"
    for case in admission_cases.metrics_cases():
        for word, (good, text) in (("create", create(target, case.manifest)), ("patch", send(target, case.manifest, ARGOCD))):
            refused = not good and rule in text and case.reason in text
            report.add(RIGHTS, f"{word} {case.text}: refused", refused, "ACCEPTED" if good else text[-120:])


@contextmanager
def strangers(target: Target) -> Iterator[dict[str, str]]:
    """Pod -> namespace. The last two may open any connection, so only the receiving side can stop them. `proof-outsider` lives in
    a namespace without any rule and even carries the label of Prometheus: the namespace counts too."""
    places = {"proof-stranger": SHOP, "proof-talker": MONITORING, "proof-outsider": OUTSIDE}
    opened = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "proof-talker", "namespace": MONITORING},
              "spec": {"podSelector": {"matchLabels": {COMPONENT: "proof-talker"}}, "policyTypes": ["Egress"], "egress": [{}]}}  # fmt: skip

    def remove() -> None:
        for name, space in places.items():
            target.kubectl("-n", space, "delete", "pod", name, "--ignore-not-found", "--grace-period=1")
        target.kubectl("-n", MONITORING, "delete", "networkpolicy", "proof-talker", "--ignore-not-found")
        target.kubectl("delete", "namespace", OUTSIDE, "--ignore-not-found")

    remove()  # what an interrupted run left behind
    try:
        target.create({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": OUTSIDE}})
        target.create(opened)
        for name, space in places.items():
            label = "prometheus" if space == OUTSIDE else name
            image = f"eshop-local/backend:{target.image_tag}"
            target.create(pod(name, component=label, namespace=space, image=image, command=["python", "-c", LISTENER]))
        for name, space in places.items():
            target.kubectl("-n", space, "wait", "--for=condition=Ready", f"pod/{name}", "--timeout=60s")
        time.sleep(10)  # the agent of the node needs a moment for new pods
        yield places
    finally:
        remove()


def paths(target: Target, places: dict[str, str]) -> list[Path]:
    """Everybody to all three, by name and, for the pods of this proof, also straight to the pod behind the Service."""
    result = []
    for name, item in services.metrics().items():
        host = f"{name}.{SHOP}.svc.cluster.local"
        address = target.get("pods", "-l", f"{COMPONENT}={item.component}", namespace=SHOP)["items"][0]["status"]["podIP"]
        for source in (FRONTEND, BACKEND, WORKER, WATCHDOG):
            if source != f"deployment/{item.component}":
                result.append(Path(source, name, host, item.port, (source, name) == (WATCHDOG, "backend-metrics"), SHOP))
        for source, space in places.items():
            result += [Path(source, name, host, item.port, False, space), Path(source, f"the pod of {name}", address, item.port, False, space)]
    return result


def answer(target: Target, name: str, port: int) -> str:
    """What Prometheus gets, asked from inside its own pod; empty when it gets nothing."""
    url = f"http://{name}.{SHOP}.svc.cluster.local:{port}/metrics"
    run = target.kubectl("-n", MONITORING, "exec", "deployment/prometheus", "--", "wget", "-qO-", "-T", "5", url, check=False)
    return run.stdout if run.returncode == 0 else ""


def from_outside(target: Target, report: Report) -> None:
    """A computer beside the cluster, and this one. The storefront answers, so a refusal is not a dead network."""
    ports = [str(item.port) for item in services.metrics().values()]
    node = docker("inspect", "--format", "{{.NetworkSettings.Networks.kind.IPAddress}}", target.node).strip()
    text = docker("run", "--rm", "--network", "kind", "--memory", "64m", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                  "--pull", "never", f"eshop-local/backend:{target.image_tag}", "python", "-c", FROM_OUTSIDE, node, str(services.NODE_PORT), *ports)  # fmt: skip
    answers = dict(line.split() for line in text.splitlines())
    report.add(CONNECTIONS, "control: a computer beside the cluster reaches the storefront", answers.get(str(services.NODE_PORT)) == "open")
    for port in ports:
        report.add(CONNECTIONS, f"a computer beside the cluster -> port {port} is refused", answers.get(port, "open") != "open", answers.get(port, "?"))
        with socket.socket() as here:
            here.settimeout(3)
            report.add(CONNECTIONS, f"this computer -> port {port} is refused", here.connect_ex(("127.0.0.1", int(port))) != 0)


def prove_connections(target: Target, report: Report) -> None:
    with strangers(target) as places:
        api = [Path(name, "Kubernetes API", "kubernetes.default.svc.cluster.local", 443, True, places[name]) for name in ("proof-talker", "proof-outsider")]
        for path, found in probe(target, [*paths(target, places), *api]).items():  # `api` shows that these two can connect at all
            who = f"{path.source.removeprefix('deployment/')} in {path.namespace} -> {path.target}:{path.port}"
            report.add(CONNECTIONS, f"{who} is {'allowed' if path.allowed else 'refused'}", found == ("open" if path.allowed else "closed"), found)
        for name, item in services.metrics().items():  # at the same time, so a refusal above is not a dead process
            report.add(CONNECTIONS, f"prometheus -> {name}:{item.port} is allowed", "\neshop_" in answer(target, name, item.port))
    from_outside(target, report)
