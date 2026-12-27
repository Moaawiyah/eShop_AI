"""The rules for the projects and Applications (SHOP-087): one repository, one namespace, the kinds of the charts."""

from __future__ import annotations

from typing import Any

from chart_checks.render import Document
from chart_checks.rules import COMPONENT

REPOSITORY = "https://github.com/Moaawiyah/eShop_AI.git"
HERE = {"server": "https://kubernetes.default.svc", "namespace": "eshop"}
KINDS = {("", "ConfigMap"), ("", "PersistentVolumeClaim"), ("", "Service"), ("apps", "Deployment"),
         ("apps", "StatefulSet"), ("batch", "Job"), ("networking.k8s.io", "NetworkPolicy")}  # fmt: skip
OBJECTS = {  # beside the network policies (chart_checks/network.py)
    "ConfigMap/postgres-init", "ConfigMap/postgres-no-gosu", "ConfigMap/redis-start", "PersistentVolumeClaim/media",
    "Service/mailpit", "Service/postgres", "Service/redis", "Service/backend", "Service/frontend",
    "StatefulSet/postgres", "Deployment/redis", "Deployment/mailpit", "Deployment/backend", "Deployment/worker",
    "Deployment/frontend", "Job/migrate",
}  # fmt: skip
PRUNE = {"eshop-data": False, "eshop-app": True}
VALUES = {"eshop-data": [], "eshop-app": ["values-local.yaml", "values-image.yaml"]}
FORBIDDEN_OPTIONS = ("Replace=true", "Force=true", "CreateNamespace=true", "Validate=false")
PROJECT_FIELDS = {"description", "sourceRepos", "destinations", "clusterResourceWhitelist", "namespaceResourceWhitelist"}


def project_problems(documents: list[Document]) -> list[str]:
    specs: dict[str, dict[str, Any]] = {d["metadata"]["name"]: d["spec"] for d in documents}
    if specs.keys() != {"eshop", "default"}:
        return ["projects: more or fewer than agreed"]
    spec, closed = specs["eshop"], specs["default"]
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


def object_problems(documents: list[Document]) -> list[str]:
    """What the Applications apply. A pod gets the connections and the visitors of its label, so a second workload with the
    label of another one would share both; Argo CD and the API server accept that."""
    others = [d for d in documents if d["kind"] != "NetworkPolicy"]
    names = [f"{d['kind']}/{d['metadata']['name']}" for d in others]
    found = [f"{name}: not an agreed object" for name in names if name not in OBJECTS]
    found += [f"{name}: missing" for name in sorted(OBJECTS - set(names))]
    found += [f"{name}: exists twice" for name in sorted(set(names)) if names.count(name) > 1]
    for document in others:
        template = document["spec"].get("template") if document["kind"] in ("Deployment", "StatefulSet", "Job") else None
        if template and template["metadata"]["labels"].get(COMPONENT) != document["metadata"]["name"]:
            found.append(f"{document['kind']}/{document['metadata']['name']}: its pods have the label of another one")
    return found


def application_problems(documents: list[Document]) -> list[str]:
    if sorted(d["metadata"]["name"] for d in documents) != sorted(PRUNE):
        return ["applications: more or fewer than agreed"]
    problems = []
    for document in documents:
        name, spec = document["metadata"]["name"], document["spec"]
        source, policy = spec.get("source", {}), spec.get("syncPolicy", {})
        automated, helm = policy.get("automated", {}), source.get("helm", {})
        checks = {
            "is not in project eshop": spec.get("project") == "eshop" and document["metadata"].get("namespace") == "argocd",
            "goes somewhere else": spec.get("destination") == HERE,
            "does not follow main": (source.get("repoURL"), source.get("targetRevision")) == (REPOSITORY, "main"),
            "uses another chart": source.get("path") == f"deployment/helm/{name}" and "sources" not in spec,
            "sets values outside the reviewed files": helm.keys() <= {"releaseName", "valueFiles"}
            and helm.get("valueFiles", []) == VALUES[name] and helm.get("releaseName") == name,
            "does not repair changes by itself": automated.get("selfHeal") is True and automated.get("enabled", True) is True,
            "prune is not as decided": automated.get("prune") is PRUNE[name] and not automated.get("allowEmpty"),
            "repeats without a limit": 0 < policy.get("retry", {}).get("limit", -1) <= 5,
            "has a dangerous sync option": not set(policy.get("syncOptions", [])) & set(FORBIDDEN_OPTIONS),
            "would delete the application together with itself": "finalizers" not in document["metadata"],
            "hides differences": "ignoreDifferences" not in spec,
        }  # fmt: skip
        problems += [f"{name}: {text}" for text, passed in checks.items() if not passed]
    return problems
