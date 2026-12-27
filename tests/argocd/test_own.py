"""`argocd verify` notices every change by hand to Argo CD itself (scripts/gitops/own.py). The cluster is a stub that holds
exactly what the installation creates, with one change at a time."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from gitops import install, own, render, source

MAIN = source.Source(source.REPOSITORY, "main", "c" * 40)
ADDRESS = "172.19.0.2/32"
Change = Callable[[list[Any]], Any]


class Own(unittest.TestCase):
    def setUp(self) -> None:
        self.text = render._installation().replace(install.API_SERVER, ADDRESS)
        self.live = render.parse(self.text) + render.file("projects.yaml")

    def problems(self, at: source.Source = MAIN) -> list[str]:
        stub = mock.Mock()
        kinds = {plural.partition(".")[0]: kind for kind, plural in own.KINDS.items()}

        def kubectl(_: str, space: str, __: str, names: str, *___: str) -> Any:
            wanted = {kinds[name.partition(".")[0]] for name in names.split(",")}
            items = [d for d in self.live if d["kind"] in wanted and d["metadata"].get("namespace") == space]
            return mock.Mock(stdout=json.dumps({"items": items}))

        stub.kubectl.side_effect = kubectl
        stub.get.side_effect = lambda *_, **__: {"items": [d for d in self.live if d["kind"] == "AppProject"]}
        with mock.patch.object(own.install, "fitted", return_value=self.text):
            return own.problems(stub, at)

    def named(self, kind: str, name: str) -> Any:
        return next(d for d in self.live if (d["kind"], d["metadata"]["name"]) == (kind, name))

    def test_the_installation_itself(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_one_change_by_hand(self) -> None:
        def container(name: str) -> Any:
            kind = "StatefulSet" if name.endswith("controller") else "Deployment"
            return self.named(kind, name)["spec"]["template"]["spec"]["containers"][0]

        cases: dict[str, Callable[[], Any]] = {
            "ConfigMap/argocd-cmd-params-cm": lambda: self.named("ConfigMap", "argocd-cmd-params-cm")["data"].update({"server.disable.auth": "true"}),
            "ConfigMap/argocd-rbac-cm": lambda: self.named("ConfigMap", "argocd-rbac-cm")["data"].update({"policy.csv": "g, x, role:admin"}),
            "Role/argocd-services": lambda: self.named("Role", "argocd-services")["rules"][0]["verbs"].append("delete"),
            "RoleBinding/argocd-services": lambda: self.named("RoleBinding", "argocd-services")["subjects"].append(
                {"kind": "User", "name": "x"}),
            "NetworkPolicy/controller-and-server-out": lambda: self.named("NetworkPolicy", "controller-and-server-out")["spec"]["egress"].append({}),
            "Deployment/argocd-server": lambda: container("argocd-server")["args"].append("--disable-auth"),
            "Deployment/argocd-repo-server": lambda: container("argocd-repo-server").update(image="other"),
            "StatefulSet/argocd-application-controller": lambda: container("argocd-application-controller")["env"].append({"name": "X", "value": "1"}),
            "AppProject eshop": lambda: self.named("AppProject", "eshop")["spec"]["destinations"].append({"server": "*", "namespace": "*"}),
            "AppProject default": lambda: self.named("AppProject", "default")["spec"].update(sourceRepos=["*"]),
        }  # fmt: skip
        for expected, change in cases.items():
            with self.subTest(expected):
                self.setUp()
                change()
                found = self.problems()
                self.assertEqual((len(found), expected in found[0]), (1, True), found)

    def test_something_added_or_missing(self) -> None:
        for space in ("argocd", "eshop"):
            self.setUp()
            extra = copy.deepcopy(self.named("Role", "argocd-services"))
            extra["metadata"] |= {"name": "extra", "namespace": space}
            self.live.append(extra)
            self.assertEqual(self.problems(), [f"Role/extra in {space}: unknown to Git"])
        self.setUp()
        self.live.remove(self.named("NetworkPolicy", "default-deny"))
        self.assertEqual(self.problems(), ["NetworkPolicy/default-deny in argocd: missing or changed by hand"])

    def test_a_test_source_is_allowed_only_when_asked_for(self) -> None:
        local = source.Source(source.LOCAL_REPOSITORY, "local", "d" * 40)
        self.live += [d for d in render.file("local-source.yaml") if d["kind"] == "NetworkPolicy"]
        self.assertEqual(self.problems(), ["NetworkPolicy/git-source-in in argocd: unknown to Git",
                                           "NetworkPolicy/repo-server-to-git-source in argocd: unknown to Git"])  # fmt: skip
        self.assertEqual(self.problems(local), ["AppProject eshop: missing, changed or unknown"])
        self.named("AppProject", "eshop")["spec"]["sourceRepos"] = [source.LOCAL_REPOSITORY]
        self.assertEqual(self.problems(local), [])


if __name__ == "__main__":
    unittest.main()
