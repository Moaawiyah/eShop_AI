"""Kubernetes itself is asked: every verb on every kind that matters, in four namespaces, for both accounts of Argo CD."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from itertools import product

from cluster_proofs.core import Report, Target

from ..admission import policy
from ..rules_access import ACCOUNTS, CONTROLLER, NETWORK, ROLES, SERVER

PROOF = "rights"
VERBS = ("get", "list", "create", "update", "patch", "delete", "deletecollection")
KINDS = [
    ("", kind) for kind in ("configmaps", "secrets", "services", "persistentvolumeclaims", "pods", "serviceaccounts", "events",
                         "endpoints")
]
KINDS += [("apps", kind) for kind in ("deployments", "statefulsets", "replicasets", "daemonsets")] + [("batch", "jobs")]
KINDS += [(NETWORK, "networkpolicies"), (NETWORK, "ingresses"), ("discovery.k8s.io", "endpointslices")]
KINDS += [("rbac.authorization.k8s.io", kind) for kind in ("roles", "rolebindings")]
CLUSTER = [("", "namespaces"), ("", "nodes"), ("", "persistentvolumes"), (NETWORK, "ingressclasses"),
           ("apiextensions.k8s.io", "customresourcedefinitions"),
           *(("admissionregistration.k8s.io", kind) for kind in (
               "validatingadmissionpolicies", "validatingadmissionpolicybindings", "mutatingadmissionpolicies",
               "mutatingadmissionpolicybindings", "validatingwebhookconfigurations", "mutatingwebhookconfigurations")),
           ("rbac.authorization.k8s.io", "clusterroles"), ("rbac.authorization.k8s.io", "clusterrolebindings")]  # fmt: skip
Question = tuple[str, str, str, str, str]  # account, namespace, group, resource, verb


def account(name: str) -> str:
    return f"--as=system:serviceaccount:argocd:{name}"


def expected(question: Question) -> bool:
    name, space, group, resource, verb = question
    return any(
        (group, resource, verb, "") in wanted for key, wanted in ROLES.items() if key[0] == space and ACCOUNTS[key] == name
    )


def questions() -> list[Question]:
    places = [(space, *kind) for space, kind in product(("eshop", "argocd", "default", "kube-system"), KINDS)]
    places += [("", *kind) for kind in CLUSTER]
    return [(name, *place, verb) for name, place, verb in product((CONTROLLER, SERVER), places, VERBS)]


def answer(target: Target, question: Question) -> bool | None:
    name, space, group, resource, verb = question
    where = ["-n", space] if space else []
    text = target.kubectl(
        "auth", "can-i", verb, f"{resource}.{group}" if group else resource, *where, account(name), check=False
    ).stdout
    return {"yes": True, "no": False}.get(text.split()[0] if text.split() else "")


def prove(target: Target, report: Report) -> None:
    asked = questions()
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = dict(zip(asked, pool.map(lambda question: answer(target, question), asked), strict=True))
    for name, space in product((CONTROLLER, SERVER), ("eshop", "argocd", "default", "kube-system", "")):
        mine = {question: found for question, found in answers.items() if question[:2] == (name, space)}
        wrong = [" ".join(q[2:]) for q, found in mine.items() if found is not expected(q)]
        allowed = sum(found is True for found in mine.values())
        report.add(PROOF, f"{name} in {space or 'the whole cluster'}: exactly the agreed rights", not wrong,
                   ", ".join(wrong[:5]) or f"{allowed} of {len(mine)} allowed")  # fmt: skip
    for space, wanted in (("eshop", True), ("argocd", False), ("default", False), ("kube-system", False)):
        # An approved policy, so that in `eshop` only the rights decide.
        approved = policy("worker-to-redis-in") | {"metadata": {"name": "worker-to-redis-in", "namespace": space}}
        run = target.kubectl("apply", "--server-side", "--force-conflicts", "--dry-run=server", "-f", "-", account(CONTROLLER),
                             check=False, stdin=json.dumps(approved))  # fmt: skip
        good = run.returncode == 0 if wanted else run.returncode != 0 and "forbidden" in run.stderr.lower()
        report.add(
            PROOF,
            f"a network policy in {space}: Kubernetes {'accepts' if wanted else 'refuses'} it",
            good,
            run.stderr.strip()[-120:],
        )
