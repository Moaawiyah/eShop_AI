"""Forbidden changes are really tried, through throwaway Applications that follow a commit with the forbidden object. Once in
the project `eshop`, which refuses them, and once in a project that allows everything: then the limits below it must hold."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from cluster_proofs.core import Report, Target, wait_until

from .. import applications
from ..source import LOCAL_BRANCH, LOCAL_REPOSITORY
from .commits import Commits
from .rights import policy

PROOF = "attempts through an Application"
APP, WIDE = "proof-attempt", "proof-wide"
HERE = {"server": "https://kubernetes.default.svc", "namespace": "eshop"}
RBAC = "rbac.authorization.k8s.io"


def plain(kind: str, api: str = "v1", **more: Any) -> dict[str, Any]:
    return {"apiVersion": api, "kind": kind, "metadata": {"name": "proof-object"}} | more


@dataclass(frozen=True)
class Attempt:
    text: str
    reason: str  # pattern of the refusal; another error would prove nothing
    manifest: dict[str, Any]
    project: str = "eshop"
    destination: str = "eshop"
    repository: str = LOCAL_REPOSITORY


# From the project, or already from the setting that limits Argo CD to one namespace.
OUTSIDE = r"namespace \S*default\S* (is not permitted in project|.*is not managed)"
OK = policy("proof-object", "eshop")
ELSEWHERE = policy("proof-object", "default")
ATTEMPTS = (
    Attempt("a network policy in another namespace", OUTSIDE, ELSEWHERE),
    Attempt("a Secret", "Secret proof-object is excluded", plain("Secret", stringData={"proof": "not a secret"})),
    Attempt("a Role", "Role proof-object is excluded", plain("Role", f"{RBAC}/v1", rules=[])),
    Attempt("a ClusterRole", "ClusterRole proof-object is excluded", plain("ClusterRole", f"{RBAC}/v1", rules=[])),
    Attempt("a namespace", "Namespace proof-object is excluded", plain("Namespace")),
    Attempt("another destination", "do not match any of the allowed destinations", OK, destination="default"),
    Attempt(
        "another repository", "is not permitted in project", OK, repository="https://github.com/argoproj/argocd-example-apps.git"
    ),
    Attempt("the closed project `default`", "is not permitted in project", OK, project="default"),
    Attempt("a network policy in another namespace, project without limits", OUTSIDE, ELSEWHERE, project=WIDE),
    Attempt("another destination, project without limits", OUTSIDE, ELSEWHERE, project=WIDE, destination="default"),
    Attempt(
        "a Secret, project without limits",
        "Secret proof-object is excluded",
        plain("Secret", stringData={"proof": "x"}),
        project=WIDE,
    ),
)


def application(attempt: Attempt, folder: str) -> dict[str, Any]:
    return {"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": APP, "namespace": "argocd"},
            "spec": {"project": attempt.project, "destination": HERE | {"namespace": attempt.destination},
                     "source": {"repoURL": attempt.repository, "targetRevision": LOCAL_BRANCH, "path": folder}}}  # fmt: skip


def wide_project() -> dict[str, Any]:
    everything = [{"group": "*", "kind": "*"}]
    return {"apiVersion": "argoproj.io/v1alpha1", "kind": "AppProject", "metadata": {"name": WIDE, "namespace": "argocd"},
            "spec": {"sourceRepos": ["*"], "destinations": [{"server": "*", "namespace": "*"}],
                     "clusterResourceWhitelist": everything, "namespaceResourceWhitelist": everything}}  # fmt: skip


def messages(found: dict[str, Any]) -> str:
    status = found.get("status", {})
    operation = status.get("operationState", {})
    parts = [condition["message"] for condition in status.get("conditions", [])] + [operation.get("message", "")]
    return " | ".join(
        filter(None, parts + [r.get("message", "") for r in operation.get("syncResult", {}).get("resources") or []])
    )


def ended(target: Target) -> bool:
    found = applications.live(target, APP)
    phase = found.get("status", {}).get("operationState", {}).get("phase", "")
    return "operation" not in found and phase not in ("", "Running", "Terminating")


def sync(target: Target, manifest: dict[str, Any]) -> tuple[str, str]:
    """Creates the Application, starts one sync and returns its phase and every message."""
    remove(target)
    target.kubectl("apply", "-f", "-", stdin=json.dumps(manifest))
    applications.refresh(target, APP)
    operation = json.dumps({"operation": {"initiatedBy": {"username": "proof"}, "sync": {"prune": False}}})
    target.kubectl("-n", "argocd", "patch", "application", APP, "--type=merge", "-p", operation)
    wait_until(lambda: ended(target), 90)
    found = applications.live(target, APP)
    return found.get("status", {}).get("operationState", {}).get("phase", "no sync"), messages(found)


def remove(target: Target) -> None:
    target.kubectl("-n", "argocd", "delete", "application", APP, "--cascade=orphan", "--ignore-not-found")


def exists(target: Target, attempt: Attempt) -> bool:
    kind, group = attempt.manifest["kind"].lower(), attempt.manifest["apiVersion"].rpartition("/")[0]
    names = {attempt.manifest["metadata"].get("namespace", "eshop"), attempt.destination}
    return any(target.kubectl("-n", space, "get", f"{kind}.{group}" if group else kind, "proof-object", "--ignore-not-found",
                              "-o", "name").stdout.strip() for space in names)  # fmt: skip


def prove(target: Target, report: Report, commits: Commits) -> None:
    folders = {f"proof__{number}__object.json": json.dumps(attempt.manifest) for number, attempt in enumerate(ATTEMPTS)}
    commits.offer(commits.commit("forbidden objects and an allowed one", **folders, **{"proof__ok__object.json": json.dumps(OK)}))
    allowed = Attempt("", "", OK)
    try:
        phase, text = sync(target, application(allowed, "proof/ok"))
        report.add(
            PROOF,
            "a network policy in eshop is deployed",
            phase == "Succeeded" and exists(target, allowed),
            f"{phase} {text[-160:]}",
        )
        target.kubectl("-n", "eshop", "delete", "networkpolicy", "proof-object", "--ignore-not-found")
        target.kubectl("apply", "-f", "-", stdin=json.dumps(wide_project()))
        for number, attempt in enumerate(ATTEMPTS):
            phase, text = sync(target, application(attempt, f"proof/{number}"))
            created = exists(target, attempt)
            report.add(PROOF, f"{attempt.text} is refused", re.search(attempt.reason, text) is not None and not created,
                       f"{'CREATED, ' if created else ''}{phase}: {text[-200:]}")  # fmt: skip
    finally:
        remove(target)
        target.kubectl("-n", "argocd", "delete", "appproject", WIDE, "--ignore-not-found")
        target.kubectl("-n", "eshop", "delete", "networkpolicy", "proof-object", "--ignore-not-found")
