"""The rules of the API server for the namespace `eshop` (deployment/kubernetes/admission.yaml): applying them with the
rights of the administrator, waiting until they are in force, and finding differences. Argo CD has no right on them."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from chart_checks import network, services
from chart_checks.render import K8S, parse
from chart_checks.rules import COMPONENT
from cluster_proofs.core import Target, wait_until

from .source import Refused

FILE = K8S / "admission.yaml"
LABEL = "app.kubernetes.io/part-of=eshop-admission"
KINDS = "validatingadmissionpolicies,validatingadmissionpolicybindings"
SPACE = "kubernetes.io/metadata.name"
WRITTEN_OUT = ("eshop-data-default-deny", "eshop-app-default-deny", "all-to-dns", "outside-to-frontend-in")  # in the file
Object = dict[str, Any]


def cel(table: dict[str, dict[str, str]]) -> str:
    return json.dumps(table).replace('"', "'")


def approved_services() -> dict[str, dict[str, str]]:
    return {name: {"chart": item.chart, "component": item.component, "port": str(item.port), "notReady": "yes" if item.not_ready else ""}
            for name, item in services.APPROVED.items()}  # fmt: skip


def connection(spec: Object) -> dict[str, str]:
    """One policy as the rules write it. Another shape fails here, and never gets a weaker rule."""
    [way] = spec["policyTypes"]
    side, other = ("ingress", "from") if way == "Ingress" else ("egress", "to")
    [rule] = spec[side]
    [peer], [port] = rule[other], rule["ports"]
    space = peer.get("namespaceSelector", {}).get("matchLabels", {}).get(SPACE, "")
    found = {"pods": spec["podSelector"]["matchLabels"][COMPONENT], "way": way, "namespace": space,
             "peer": peer["podSelector"]["matchLabels"][COMPONENT], "port": str(port["port"])}  # fmt: skip
    selector = {"podSelector": {"matchLabels": {COMPONENT: found["peer"]}}}
    if space:
        selector["namespaceSelector"] = {"matchLabels": {SPACE: space}}
    again = {"podSelector": {"matchLabels": {COMPONENT: found["pods"]}}, "policyTypes": [way],
             side: [{other: [selector], "ports": network.tcp(port["port"])}]}  # fmt: skip
    if again != spec:
        raise ValueError(f"the rules of the API server cannot express this policy: {spec}")
    return found


def text(more: dict[str, Object] | None = None) -> str:
    """The rules with the approved objects and their own checksum. `more`: additional policies, for the proofs only."""
    policies = {name: spec for name, spec in network.approved().items() if name not in WRITTEN_OUT} | (more or {})
    content = FILE.read_text(encoding="utf-8").partition("apiVersion:")
    filled = "apiVersion:" + content[2].replace("@SERVICES@", cel(approved_services()))
    filled = filled.replace("@CONNECTIONS@", cel({name: connection(spec) for name, spec in policies.items()}))
    return filled.replace("@REVISION@", hashlib.sha256(filled.encode()).hexdigest()[:12])


def revision(content: str) -> str:
    return re.findall(r"eshop admission ([0-9a-f]{12}):", content)[0]  # type: ignore[no-any-return]


def documents(content: str) -> list[Object]:
    parts = [part for part in re.split(r"^---$", content, flags=re.M) if re.search(r"^kind:", part, re.M)]
    return parse("".join(f"---\n# Source: x\n{part.strip()}\n" for part in parts))


def approved_names() -> set[str]:
    return {*services.expected(), *network.approved()}


def service(name: str, spec: Object | None = None) -> Object:
    return {"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "namespace": "eshop"},
            "spec": services.expected()[name] if spec is None else spec}  # fmt: skip


def policy(name: str, spec: Object | None = None) -> Object:
    return {"apiVersion": f"{network.GROUP}/v1", "kind": "NetworkPolicy", "metadata": {"name": name, "namespace": "eshop"},
            "spec": network.approved()[name] if spec is None else spec}  # fmt: skip


def probes() -> list[Object]:
    """One forbidden object for every rule that can be asked without a side effect."""
    stranger = service("backend") | {"metadata": {"name": "admission-probe", "namespace": "eshop"}}
    endpoints = {"apiVersion": "v1", "kind": "Endpoints", "metadata": {"name": "admission-probe", "namespace": "eshop"}}
    return [stranger, endpoints, policy("admission-probe", {"podSelector": {}})]


def refused(target: Target, manifest: Object, wanted: str, *options: str) -> bool:
    run = target.kubectl("create", "--dry-run=server", "-f", "-", *options, stdin=json.dumps(manifest), check=False)
    return run.returncode != 0 and f"eshop admission {wanted}:" in run.stderr


def apply(target: Target, content: str = "") -> None:
    """Before the namespace exists nothing can slip in. Returns only when the API server refuses with this version."""
    content = content or text()
    target.kubectl("apply", "-f", "-", stdin=content)
    target.kubectl("apply", "-f", str(K8S / "namespace.yaml"))
    for manifest in probes():
        if not wait_until(lambda manifest=manifest: refused(target, manifest, revision(content)), 60):  # type: ignore[misc]
            raise Refused(f"the API server does not refuse a forbidden {manifest['kind']} yet: nothing installed")
    if found := problems(target, content):
        raise Refused(f"the rules of the API server are not as in Git: {'; '.join(found)}")


def core(item: Object) -> Object:
    """The whole specification with the values that the API server adds, so that any other difference counts."""
    spec = json.loads(json.dumps(item["spec"]))
    if "matchConstraints" in spec:
        constraints = {"matchPolicy": "Equivalent", "objectSelector": {}} | spec["matchConstraints"]
        constraints["resourceRules"] = [{"scope": "*"} | rule for rule in constraints["resourceRules"]]
        spec["matchConstraints"] = constraints
    return spec  # type: ignore[no-any-return]


def problems(target: Target, content: str = "") -> list[str]:
    """Rules that are missing, changed or added."""
    wanted = {(d["kind"], d["metadata"]["name"]): core(d) for d in documents(content or text())}
    live = json.loads(target.kubectl("get", KINDS, "-l", LABEL, "-o", "json").stdout)["items"]
    found = {(d["kind"], d["metadata"]["name"]): core(d) for d in live}
    return [f"{kind} {name}: missing, changed or unknown" for kind, name in sorted(wanted.keys() | found.keys())
              if wanted.get((kind, name)) != found.get((kind, name))]  # fmt: skip


def unapproved(target: Target) -> list[str]:
    """Objects that were there before the rules and break them: the API server looks at them only when they change."""
    result = []
    # An update that changes only an annotation is checked like any other, and a dry run stores nothing.
    for kind in ("services", "networkpolicies"):
        run = target.kubectl("-n", "eshop", "annotate", kind, "--all", "--overwrite", "eshop.admission/check=now", "--dry-run=server",
                             check=False)  # fmt: skip
        if run.returncode != 0:
            result.append(f"existing {kind} are not approved: {run.stderr.strip()[-300:]}")
    last: list[str] = []

    def none() -> bool:
        last[:] = foreign_addresses(target)
        return not last

    wait_until(none, 10)  # the addresses follow a new pod after a moment
    return result + last


def foreign_addresses(target: Target) -> list[str]:
    """Addresses behind a Service that are not those of its pods: written by hand before the rules were there."""
    kinds = "pods,endpoints,endpointslices.discovery.k8s.io"
    items = json.loads(target.kubectl("-n", "eshop", "get", kinds, "-o", "json").stdout)["items"]
    pods = {pod["status"].get("podIP"): pod["metadata"].get("labels", {}) for pod in items if pod["kind"] == "Pod"}
    wanted = services.expected()
    found = []
    for item in (item for item in items if item["kind"] != "Pod"):
        name = item["metadata"]["name"]
        service = name if item["kind"] == "Endpoints" else item["metadata"].get("labels", {}).get("kubernetes.io/service-name", "")
        selector = wanted.get(service, {}).get("selector")
        subsets, endpoints = item.get("subsets") or [], item.get("endpoints") or []
        addresses = [a["ip"] for part in subsets for a in part.get("addresses", []) + part.get("notReadyAddresses", [])]
        addresses += [address for endpoint in endpoints for address in endpoint["addresses"]]
        ports = {port["port"] for part in [*subsets, item] for port in part.get("ports") or []}
        good = selector and all(selector.items() <= pods.get(address, {}).items() for address in addresses)
        if not good or not ports <= {wanted[service]["ports"][0]["port"]}:
            found.append(f"{item['kind']} {name}: leads to other addresses or ports than those of its pods")
    return found
