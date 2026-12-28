"""Every rule notices the mistake it exists for: the manifests are broken in one place at a time (SHOP-087)."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from gitops import render, rules

Change = Callable[[Any], Any]


def put(**values: Any) -> Change:
    return lambda target: target.update(values)


class Broken(unittest.TestCase):
    def setUp(self) -> None:
        self.install, self.projects = render.installation(), render.file("projects.yaml")
        self.apps = render.applications()

    def named(self, kind: str, name: str) -> Any:
        documents = self.install + self.projects + self.apps
        return next(d for d in documents if (d["kind"], d["metadata"]["name"]) == (kind, name))

    def expect(self, kind: str, name: str, cases: list[tuple[str, Change]]) -> None:
        for number, (expected, change) in enumerate(cases):
            with self.subTest(name=name, expected=expected, number=number):
                self.setUp()
                change(self.named(kind, name))
                found = rules.problems(self.install, self.projects, self.apps)
                self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_project(self) -> None:
        def spec(**values: Any) -> Change:
            return lambda project: project["spec"].update(values)

        def kind(group: str, name: str) -> Change:
            return lambda project: project["spec"]["namespaceResourceWhitelist"].append({"group": group, "kind": name})

        here = {"server": "https://kubernetes.default.svc"}
        self.expect("AppProject", "eshop", [
            ("another repository", spec(sourceRepos=["*"])),
            ("another repository", lambda p: p["spec"]["sourceRepos"].append("https://github.com/someone/else.git")),
            ("another destination", spec(destinations=[here | {"namespace": "*"}])),
            ("another destination", lambda p: p["spec"]["destinations"].append(here | {"namespace": "argocd"})),
            ("cluster-wide", spec(clusterResourceWhitelist=[{"group": "*", "kind": "*"}])),
            ("other kinds", kind("", "Secret")),
            ("other kinds", kind("rbac.authorization.k8s.io", "Role")),
            ("other kinds", kind("*", "*")),
            ("other kinds", lambda p: p["spec"].pop("namespaceResourceWhitelist")),
            ("role with a token", spec(roles=[{"name": "ci"}])),
            ("plain AppProjects", put(status={})),
            ("plain AppProjects", put(apiVersion="v1")),
        ])  # fmt: skip
        self.expect("AppProject", "default", [("not closed", spec(sourceRepos=["*"])),
                                              ("not closed", spec(destinations=[here | {"namespace": "eshop"}]))])  # fmt: skip

    def test_applications(self) -> None:
        def at(*path: str, **values: Any) -> Change:
            def change(target: Any) -> None:
                for key in path:
                    target = target[key]
                target.update(values)

            return change

        automated = ("spec", "syncPolicy", "automated")
        cases: list[tuple[str, Change]] = [
            ("project eshop", at("spec", project="default")),
            ("somewhere else", at("spec", "destination", namespace="kube-system")),
            ("follow main", at("spec", "source", targetRevision="feature")),
            ("follow main", at("spec", "source", repoURL="https://github.com/someone/else.git")),
            ("another chart", at("spec", "source", path="deployment/other")),
            ("another chart", at("spec", sources=[{}])),
            ("reviewed files", at("spec", "source", "helm", parameters=[{"name": "image.tag", "value": "x"}])),
            ("reviewed files", at("spec", "source", "helm", valuesObject={"a": 1})),
            ("reviewed files", at("spec", "source", "helm", valueFiles=["https://example.test/values.yaml"])),
            ("repair", at(*automated, selfHeal=False)),
            ("repair", at(*automated, enabled=False)),
            ("repair", lambda app: app["spec"]["syncPolicy"].pop("automated")),
            ("prune", at(*automated, allowEmpty=True)),
            ("without a limit", at("spec", "syncPolicy", "retry", limit=-1)),
            ("without a limit", lambda app: app["spec"]["syncPolicy"].pop("retry")),
            ("merged during", at("spec", "syncPolicy", "retry", refresh=False)),
            *(("other sync options", lambda app, option=option: app["spec"]["syncPolicy"]["syncOptions"].append(option))
              for option in ("Replace=true", "CreateNamespace=true", "RespectIgnoreDifferences=true", "FailOnSharedResource=false", "New=true")),
            ("other sync options", lambda app: app["spec"]["syncPolicy"].pop("syncOptions")),
            ("nobody approved", put(operation={"sync": {"revision": "a" * 40, "syncOptions": ["Replace=true"]}})),
            ("nobody approved", put(status={})),
            ("not an Application", put(kind="ApplicationSet")),
            ("not an Application", put(apiVersion="argoproj.io/v1beta1")),
            *(("nobody approved", at("spec", "source", **{key: {}})) for key in ("plugin", "kustomize", "directory", "chart", "ref")),
            ("nobody approved", at("spec", sourceHydrator={})),
            ("nobody approved", at("spec", "syncPolicy", managedNamespaceMetadata={})),
            ("nobody approved", at("metadata", annotations={"argocd.argoproj.io/compare-options": "IgnoreExtraneous"})),
            *(("reviewed files", at("spec", "source", "helm", **{key: "x"})) for key in ("values", "valuesObject", "parameters", "fileParameters",
                                                                                        "kubeVersion", "apiVersions", "namespace", "version")),
            ("together with itself", at("metadata", finalizers=["resources-finalizer.argocd.argoproj.io"])),
            ("hides differences", at("spec", ignoreDifferences=[{"kind": "Deployment"}])),
        ]
        self.expect("Application", "eshop-data", [*cases, ("prune", at(*automated, prune=True))])
        self.expect("Application", "eshop-app", [*cases, ("prune", at(*automated, prune=False))])

    def test_pods(self) -> None:
        def pod(change: Change) -> Change:
            return lambda workload: change(workload["spec"]["template"]["spec"])

        def container(change: Change) -> Change:
            return pod(lambda spec: change(spec["containers"][0]))

        cases: list[tuple[str, Change]] = [
            ("not a pinned one", container(put(image="quay.io/argoproj/argocd:latest"))),
            ("could be pulled", container(put(imagePullPolicy="Always"))),
            ("locked down", container(lambda c: c["securityContext"].update(readOnlyRootFilesystem=False))),
            ("locked down", container(lambda c: c["securityContext"].update(capabilities={"add": ["NET_ADMIN"]}))),
            ("as root", container(lambda c: c["securityContext"].update(runAsNonRoot=False))),
            ("seccomp", container(lambda c: c["securityContext"].update(seccompProfile={"type": "Unconfined"}))),
            ("limits are missing", container(lambda c: c["resources"].pop("limits"))),
            ("limits are missing", container(lambda c: c["resources"]["requests"].pop("memory"))),
            ("uses the host", pod(put(hostNetwork=True))),
            ("uses the host", pod(lambda spec: spec["volumes"].append({"name": "x", "hostPath": {"path": "/"}}))),
            ("not a pinned one", pod(lambda spec: spec.update(initContainers=[{"image": "x"}]))),
            ("number of pods", lambda workload: workload["spec"].update(replicas=2)),
        ]
        for name in rules.WORKLOADS:
            self.expect("StatefulSet" if name.endswith("controller") else "Deployment", name, cases)

    def test_settings_and_objects(self) -> None:
        def data(key: str, value: str) -> Change:
            return lambda document: document["data"].update({key: value})

        self.expect("ConfigMap", "argocd-cm", [
            ("anonymous", data("users.anonymous.enabled", "true")), ("exec", data("exec.enabled", "true")),
            ("accounts.admin", data("accounts.admin", "login, apiKey")), ("kustomize", data("kustomize.enable", "true")),
            ("nobody agreed", data("accounts.robot", "apiKey, login")), ("nobody agreed", data("oidc.config", "issuer: x")),
            ("nobody agreed", data("dex.config", "x")), ("nobody agreed", data("kustomize.buildOptions", "--enable-helm")),
            ("nobody agreed", data("resource.exclusions", "")), ("resource.inclusions", lambda c: c["data"].pop("resource.inclusions")),
            ("resource.inclusions", data("resource.inclusions", '- apiGroups: ["*"]\n  kinds: ["*"]\n')),
            ("unexpected content", put(binaryData={"accounts.robot": "eA=="})), ("argocd-cm: missing", put(kind="Secret")),
            ("unknown settings", lambda c: c["metadata"].update(name="argocd-notifications-cm")),
        ])  # fmt: skip
        self.expect("ConfigMap", "argocd-rbac-cm", [
            ("policy.default", data("policy.default", "role:readonly")), ("nobody agreed", data("policy.csv", "g, admin, role:admin")),
            ("nobody agreed", data("policy.extra.csv", "p, x, *, *, *, allow")), ("nobody agreed", data("scopes", "[email]")),
        ])  # fmt: skip
        self.expect("ConfigMap", "argocd-cmd-params-cm", [
            ("nobody agreed", data("server.disable.auth", "true")), ("nobody agreed", data("application.namespaces", "*")),
            ("server.insecure", lambda c: c["data"].pop("server.insecure")),
        ])  # fmt: skip
        self.expect("ConfigMap", "argocd-ssh-known-hosts-cm", [("nobody agreed", data("ssh_known_hosts", "x"))])

    def test_arguments_and_variables(self) -> None:
        """They overrule the settings of the ConfigMaps."""
        def container(change: Change) -> Change:
            return lambda workload: change(workload["spec"]["template"]["spec"]["containers"][0])

        def variable(**item: Any) -> Change:
            return container(lambda c: c.setdefault("env", []).append(item))

        other = {"configMapKeyRef": {"name": "other", "key": "x"}}
        for name in rules.WORKLOADS:
            self.expect("StatefulSet" if name.endswith("controller") else "Deployment", name, [
                ("starts with other", container(lambda c: c["args"].append("--disable-auth"))),
                ("starts with other", container(put(command=["sh"]))),
                ("starts with other", variable(name="ARGOCD_SERVER_DISABLE_AUTH", value="true")),
                ("starts with other", variable(name="ARGOCD_SERVER_DISABLE_AUTH", valueFrom=other)),
                ("starts with other", container(put(envFrom=[{"configMapRef": {"name": "other"}}]))),
            ])  # fmt: skip
        self.expect("Secret", "argocd-secret", [("with content", put(stringData={"admin.password": "x"}))])
        self.expect("Secret", "in-cluster", [("with content", put(stringData=rules.CLUSTER | {"config": '{"bearerToken":"x"}'})),
                                             ("with content", put(stringData=rules.CLUSTER | {"namespaces": ""}))])  # fmt: skip
        self.expect("Service", "argocd-server", [("open to the outside", lambda s: s["spec"].update(type="LoadBalancer")),
                                                 ("is not allowed", put(kind="Ingress")),
                                                 ("is not allowed", put(kind="ClusterRole"))])  # fmt: skip
        self.expect("Namespace", "argocd", [("unsafe pods", lambda n: n["metadata"].update(labels={}))])
        self.expect("Deployment", "argocd-redis", [("components", lambda d: d["metadata"].update(name="argocd-dex-server"))])

    def test_network(self) -> None:
        def first(side: str, direction: str, change: Change) -> Change:
            return lambda policy: change(policy["spec"][direction][-1][side])

        self.expect("NetworkPolicy", "default-deny", [("not the agreed", lambda p: p["spec"].update(policyTypes=["Ingress"])),
                                                      ("not the agreed", lambda p: p["spec"].update(egress=[{}]))])  # fmt: skip
        for name in ("redis-in", "repo-server-in"):
            self.expect("NetworkPolicy", name, [
                ("not the agreed", first("from", "ingress", lambda peers: peers.append({"namespaceSelector": {}}))),
                ("not the agreed", lambda p: p["spec"]["ingress"][0].pop("from")),
                ("not the agreed", lambda p: p["spec"]["ingress"][0].pop("ports")),
                ("not the agreed", lambda p: p["spec"]["ingress"][0]["ports"][0].update(endPort=65535)),
                ("not the agreed", lambda p: p["spec"]["ingress"][0]["ports"][0].update(protocol="UDP")),
                ("not the agreed", lambda p: p["spec"]["podSelector"].update(matchLabels={"other": "label"})),
                ("outside the namespace", lambda p: p["metadata"].update(namespace="eshop")),
            ])  # fmt: skip
        self.expect("NetworkPolicy", "repo-server-out", [
            ("not the agreed", first("to", "egress", lambda peers: peers[0]["ipBlock"].pop("except"))),
            ("not the agreed", first("to", "egress", lambda peers: peers[0]["ipBlock"]["except"].remove("10.0.0.0/8"))),
            ("not the agreed", lambda p: p["metadata"].update(name="another")),
        ])  # fmt: skip


if __name__ == "__main__":
    unittest.main()
