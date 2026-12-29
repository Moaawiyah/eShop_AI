"""What the API server refuses, asked with the rights of Argo CD and of the administrator (deployment/kubernetes/admission.yaml),
and the port of the storefront, which only this computer may reach. Dry runs: nothing is changed."""

from __future__ import annotations

import json
from typing import Any

from chart_checks import network
from chart_checks import services as approved_services
from cluster_proofs.core import Report, Target
from cluster_proofs.lifecycle import docker

from .. import admission, admission_cases
from ..rules_access import CONTROLLER
from .rights import account

PROOF = "limits of the API server"
NAME = "proof-one-to-proof-two-in"  # approved while the proofs run; no pod has these labels, so it opens nothing
SPEC = {"podSelector": {"matchLabels": {"app.kubernetes.io/component": "proof-two"}}, "policyTypes": ["Ingress"],
        "ingress": [{"from": [{"podSelector": {"matchLabels": {"app.kubernetes.io/component": "proof-one"}}}],
                     "ports": [{"port": 9, "protocol": "TCP"}]}]}  # fmt: skip


def services(target: Target) -> dict[str, tuple[str, Any]]:
    """Version and content of everything that decides about connections."""
    items = target.get("services,networkpolicies", namespace="eshop")["items"]
    return {f"{d['kind']}/{d['metadata']['name']}": (d["metadata"]["resourceVersion"], d["spec"]) for d in items}


def send(target: Target, manifest: admission.Object, *options: str) -> tuple[bool, str]:
    """Asks for exactly this object. `apply` would merge it with what is there, and a missing selector would simply stay."""
    kind, name = manifest["kind"].lower(), manifest["metadata"]["name"]
    if name in admission.approved_names():
        change = json.dumps([{"op": "replace", "path": "/spec", "value": manifest["spec"]}])
        run = target.kubectl("-n", "eshop", "patch", kind, name, "--type=json", "-p", change, "--dry-run=server", *options, check=False)
    if name not in admission.approved_names() or "(NotFound)" in run.stderr:  # those for traces exist only while traces are on
        run = target.kubectl("create", "--dry-run=server", "-f", "-", *options, stdin=json.dumps(manifest), check=False)
    return run.returncode == 0, run.stderr.strip()


def prove(target: Target, report: Report) -> None:
    found = admission.problems(target) + admission.unapproved(target)
    report.add(PROOF, "the rules are as in Git and every existing object fulfils them", not found, "; ".join(found)[:300])
    approved = [admission.service(name) for name in approved_services.expected()]
    approved += [admission.policy(name) for name in network.approved()]
    refused = [f"{d['metadata']['name']}: {text}" for d in approved for good, text in [send(target, d, account(CONTROLLER))] if not good]
    report.add(PROOF, f"Argo CD may apply all {len(approved)} approved objects", not refused, "; ".join(refused)[:300])
    wanted = admission.revision(admission.text())
    for case in (case for case in admission_cases.cases() if case.update):
        good, text = send(target, case.manifest, account(CONTROLLER))
        report.add(PROOF, f"{case.text}: refused for Argo CD", not good and f"eshop admission {wanted}:" in text and case.reason in text,
                   "ACCEPTED" if good else text[-160:])  # fmt: skip
    for manifest in admission.probes():
        report.add(PROOF, f"a forbidden {manifest['kind']} is refused even for the administrator", admission.refused(target, manifest, wanted))
    for name, allowed in (("eshop-app-default-deny", False), ("eshop-data-default-deny", False), ("worker-to-mailpit-in", True)):
        run = target.kubectl("-n", "eshop", "delete", "networkpolicy", name, "--dry-run=server", account(CONTROLLER), check=False)
        good = run.returncode == 0 if allowed else "may not delete the default deny" in run.stderr
        report.add(PROOF, f"Argo CD {'may' if allowed else 'may not'} delete {name}", good, run.stderr.strip()[-160:])
    bindings = docker("port", target.node).splitlines()
    good = bool(bindings) and all("-> 127.0.0.1:" in line for line in bindings)
    report.add(PROOF, "every published port of the cluster is bound to 127.0.0.1", good, "; ".join(bindings))
