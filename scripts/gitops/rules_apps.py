"""The rules for the projects and Applications (SHOP-087): one repository, one namespace, the kinds of the charts.
What the charts contain is checked by chart_checks, with exactly the value files that are required here (picture.USED)."""

from __future__ import annotations

from typing import Any

from chart_checks.picture import USED
from chart_checks.render import Document

REPOSITORY = "https://github.com/Moaawiyah/eShop_AI.git"
HERE = {"server": "https://kubernetes.default.svc", "namespace": "eshop"}
KINDS = {("", "ConfigMap"), ("", "PersistentVolumeClaim"), ("", "Service"), ("apps", "Deployment"),
         ("apps", "StatefulSet"), ("batch", "Job"), ("networking.k8s.io", "NetworkPolicy")}  # fmt: skip
PRUNE = {"eshop-data": False, "eshop-app": True}
OPTIONS = {"eshop-data": ["FailOnSharedResource=true"], "eshop-app": ["FailOnSharedResource=true", "PruneLast=true"]}
TOP = {"apiVersion", "kind", "metadata", "spec"}  # not `operation`, which starts a sync of its own, and not `status`
VERSION = "argoproj.io/v1alpha1"
# Nothing else: `plugin`, `kustomize`, `directory` or `sourceHydrator` would render something that no check has seen.
APPLICATION_FIELDS = {
    "metadata": {"name", "namespace"},
    "spec": {"project", "source", "destination", "revisionHistoryLimit", "syncPolicy"},
    "source": {"repoURL", "targetRevision", "path", "helm"},
    "syncPolicy": {"automated", "syncOptions", "retry"},
}
PROJECT_FIELDS = {"description", "sourceRepos", "destinations", "clusterResourceWhitelist", "namespaceResourceWhitelist"}


def project_problems(documents: list[Document]) -> list[str]:
    specs: dict[str, dict[str, Any]] = {d["metadata"]["name"]: d["spec"] for d in documents}
    if specs.keys() != {"eshop", "default"}:
        return ["projects: more or fewer than agreed"]
    spec, closed = specs["eshop"], specs["default"]
    if any(d.keys() != TOP or (d["apiVersion"], d["kind"]) != (VERSION, "AppProject") for d in documents):
        return ["projects: not two plain AppProjects"]
    kinds = {(item["group"], item["kind"]) for item in spec.get("namespaceResourceWhitelist", [])}
    checks = {
        "eshop: another repository is allowed": spec.get("sourceRepos") == [REPOSITORY],
        "eshop: another destination is allowed": spec.get("destinations") == [HERE],
        "eshop: cluster-wide objects are allowed": not spec.get("clusterResourceWhitelist"),
        "eshop: other kinds than those of the charts": kinds == KINDS,
        "eshop: unexpected setting, for example a role with a token": spec.keys() <= PROJECT_FIELDS,
        "default: is not closed": not any(value for key, value in closed.items() if key != "description"),
    }
    return [f"project {text}" for text, passed in checks.items() if not passed]


def application_problems(documents: list[Document]) -> list[str]:
    if sorted(d["metadata"]["name"] for d in documents) != sorted(PRUNE):
        return ["applications: more or fewer than agreed"]
    problems = []
    for document in documents:
        name, spec = document["metadata"]["name"], document["spec"]
        source, policy = spec.get("source", {}), spec.get("syncPolicy", {})
        parts = {"metadata": document["metadata"], "spec": spec, "source": source, "syncPolicy": policy}
        automated, helm = policy.get("automated", {}), source.get("helm", {})
        checks = {
            "is not in project eshop": spec.get("project") == "eshop" and document["metadata"].get("namespace") == "argocd",
            "goes somewhere else": spec.get("destination") == HERE,
            "does not follow main": (source.get("repoURL"), source.get("targetRevision")) == (REPOSITORY, "main"),
            "uses another chart": source.get("path") == f"deployment/helm/{name}" and "sources" not in spec,
            "sets values outside the reviewed files": helm.keys() <= {"releaseName", "valueFiles"}
            and helm.get("valueFiles", []) == list(USED[name]) and helm.get("releaseName") == name,
            "does not repair changes by itself": automated.get("selfHeal") is True and automated.get("enabled", True) is True,
            "prune is not as decided": automated.get("prune") is PRUNE[name] and not automated.get("allowEmpty"),
            "repeats without a limit": 0 < policy.get("retry", {}).get("limit", -1) <= 5,
            "does not use a fix that is merged during its attempts": policy.get("retry", {}).get("refresh") is True,
            "has other sync options": policy.get("syncOptions") == OPTIONS[name],
            "is not an Application": (document.get("apiVersion"), document["kind"]) == (VERSION, "Application"),
            "would delete the application together with itself": "finalizers" not in document["metadata"],
            "has a setting that nobody approved": document.keys() == TOP and all(parts[key].keys() <= known for key, known in APPLICATION_FIELDS.items()),
            "hides differences": "ignoreDifferences" not in spec,
        }  # fmt: skip
        problems += [f"{name}: {text}" for text, passed in checks.items() if not passed]
    return problems
