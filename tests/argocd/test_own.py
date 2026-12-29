"""`argocd verify` notices every change by hand to Argo CD itself (scripts/gitops/own.py). The cluster is a stub that holds
exactly what the installation creates, with one change at a time."""

from __future__ import annotations

import contextlib
import copy
import io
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


def plural(document: Any) -> str:
    kind = document["kind"].lower()
    return kind[:-1] + "ies" if kind.endswith("y") else kind + "s"


class Cluster:
    """Answers like the API server, which stores exactly `live`. It has no defaults; tests/admission asks a real one."""

    def __init__(self, live: list[Any]) -> None:
        self.live, self.calls = live, []

    def get(self, kind: str, *_: str, namespace: str) -> Any:
        return {"items": [d for d in self.live if plural(d) == kind and d["metadata"].get("namespace") == namespace]}

    def kubectl(self, *args: str, stdin: str = "") -> Any:
        self.calls.append(" ".join(args))
        if "patch" in args:
            return mock.Mock(stdout="")
        if "create" in args:
            return mock.Mock(stdout="\n".join(json.dumps(d, indent=1) for d in json.loads(stdin)["items"]))
        space = args[1] if args[0] == "-n" else None
        kinds = {name.partition(".")[0] for name in args[args.index("get") + 1].split(",")} | ({"secrets"} if "secret" in args else set())
        items = [d for d in self.live if plural(d) in kinds and space in (None, d["metadata"].get("namespace"))]
        if args[-1].startswith("jsonpath"):
            return mock.Mock(stdout=" ".join(d["metadata"]["name"] for d in items))
        if "--ignore-not-found" in args:
            items = [d for d in items if d["metadata"]["name"] == args[args.index("get") + 2]]
            return mock.Mock(stdout=json.dumps(items[0]) if items else "")
        return mock.Mock(stdout=json.dumps({"items": items}))


class Own(unittest.TestCase):
    def setUp(self) -> None:
        self.text = render._installation().replace(install.API_SERVER, ADDRESS)
        self.live = render.parse(self.text) + render.file("projects.yaml") + render.applications()
        for name in ("argocd-redis", "argocd-initial-admin-secret"):
            self.add("Secret", name)

    def add(self, kind: str, name: str, space: str = "argocd", **fields: Any) -> Any:
        owner = fields.pop("owner", None)
        more = {"ownerReferences": [{"controller": True, "kind": owner[0], "name": owner[1]}]} if owner else {}
        self.live.append({"kind": kind, "metadata": {"name": name, "namespace": space} | more} | fields)
        return self.live[-1]

    def problems(self, at: source.Source = MAIN) -> list[str]:
        self.cluster: Any = Cluster(self.live)
        with mock.patch.object(own.install, "fitted", return_value=self.text):
            return own.problems(self.cluster, at)

    def named(self, kind: str, name: str) -> Any:
        return next(d for d in self.live if (d["kind"], d["metadata"]["name"]) == (kind, name))

    def test_the_installation_itself(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_the_monitoring_is_known_and_compared_too(self) -> None:
        parts = [d for d in render.parse(own.MONITORING.read_text(encoding="utf-8")) if d["metadata"]["namespace"] == "eshop"]
        self.assertEqual([d["kind"] for d in parts], ["Role", "RoleBinding"])
        self.live += copy.deepcopy(parts)
        self.assertEqual(self.problems(), [])
        self.named("Role", "kube-state-metrics")["rules"][0]["resources"].append("secrets")
        self.named("RoleBinding", "kube-state-metrics")["subjects"].append({"kind": "ServiceAccount", "name": "argocd-server", "namespace": "argocd"})
        self.assertEqual(self.problems(), [f"{kind}/kube-state-metrics in eshop: missing or changed by hand" for kind in ("Role", "RoleBinding")])
        self.live = [d for d in self.live if d["metadata"]["name"] != "kube-state-metrics"]
        self.add("Role", "kube-state-metrics", rules=[])  # the name is known in `eshop` only
        self.assertEqual(self.problems(), ["Role/kube-state-metrics in argocd: unknown to Git"])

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
            "Service/argocd-server": lambda: self.named("Service", "argocd-server")["spec"].update(type="NodePort"),
            "Service/argocd-redis": lambda: self.named("Service", "argocd-redis")["spec"].update(clusterIP="None"),
            "Service/argocd-repo-server": lambda: self.named("Service", "argocd-repo-server")["spec"].update(externalIPs=["203.0.113.7"]),
            "Secret/in-cluster": lambda: self.named("Secret", "in-cluster").update(stringData={"namespaces": ""}),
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

    def test_every_part_of_a_pod_is_compared(self) -> None:
        """The security review changed these by hand, and `verify` said nothing."""
        cases: dict[str, Change] = {
            "hostPath": lambda pod: pod["spec"]["volumes"].append({"name": "node", "hostPath": {"path": "/"}}),
            "privileged": lambda pod: pod["spec"]["containers"][0]["securityContext"].update(privileged=True),
            "label": lambda pod: pod["metadata"]["labels"].update({"app.kubernetes.io/name": "argocd-repo-server"}),
            "annotation": lambda pod: pod["metadata"].setdefault("annotations", {}).update(x="y"),
            "account": lambda pod: pod["spec"].update(serviceAccountName="default"),
            "another container": lambda pod: pod["spec"]["containers"].append({"name": "x", "image": "x"}),
            "host network": lambda pod: pod["spec"].update(hostNetwork=True),
            "mount": lambda pod: pod["spec"]["containers"][0]["volumeMounts"].append({"name": "x", "mountPath": "/x"}),
            "start command": lambda pod: pod["spec"]["containers"][0].update(lifecycle={"postStart": {"exec": {"command": ["x"]}}}),
        }  # fmt: skip
        for name, change in cases.items():
            for kind, workload in (("StatefulSet", "argocd-application-controller"), ("Deployment", "argocd-redis")):
                with self.subTest(name=name, workload=workload):
                    self.setUp()
                    change(self.named(kind, workload)["spec"]["template"])
                    self.assertEqual(self.problems(), [f"{kind}/{workload} in argocd: missing or changed by hand"])

    def test_installing_again_undoes_changes_by_hand(self) -> None:
        """`kubectl apply` keeps what was added. A real API server: tests/admission/test_verify_installation.py."""
        self.named("Service", "argocd-server")["spec"].update(type="NodePort", clusterIP="10.96.0.7", clusterIPs=["10.96.0.7"])
        self.named("ConfigMap", "argocd-cm")["binaryData"] = {"x": "eA=="}
        self.named("Secret", "in-cluster")["stringData"] = {"namespaces": ""}
        self.add("Role", "extra", rules=[])
        self.problems()
        self.cluster.calls.clear()
        with mock.patch.object(own.install, "fitted", return_value=self.text), contextlib.redirect_stdout(io.StringIO()):
            own.restore(self.cluster, MAIN)
        patches = [call for call in self.cluster.calls if " patch " in call]
        self.assertEqual([call.split()[3] for call in patches], ["configmap/argocd-cm", "service/argocd-server", "secret/in-cluster"])
        self.assertIn('{"op": "remove", "path": "/binaryData"}', patches[0])
        [service] = json.loads(patches[1][patches[1].index("[") :])
        self.assertEqual((service["value"].get("type"), service["value"]["clusterIP"]), (None, "10.96.0.7"))  # the address stays

    def test_the_web_page_that_runs_is_named(self) -> None:
        self.named("Deployment", "argocd-server")["spec"]["replicas"] = 1
        self.assertEqual(self.problems(), ["the web page of Argo CD is running: end `argocd ui`"])
        self.named("Deployment", "argocd-server")["spec"]["template"]["spec"]["hostNetwork"] = True
        self.assertIn("Deployment/argocd-server in argocd: missing or changed by hand", self.problems())

    def test_foreign_bindings(self) -> None:
        role = {"roleRef": {"kind": "ClusterRole", "name": "cluster-admin"}}
        for subject in (
            {"kind": "ServiceAccount", "name": "argocd-server", "namespace": "argocd"},
            {"kind": "ServiceAccount", "name": "argocd-application-controller", "namespace": "argocd"},
            {"kind": "User", "name": "system:serviceaccount:argocd:argocd-server"},
            {"kind": "Group", "name": "system:serviceaccounts:argocd"},
            {"kind": "Group", "name": "system:serviceaccounts"},
            {"kind": "Group", "name": "system:authenticated"},
        ):
            for kind, space in (("ClusterRoleBinding", ""), ("RoleBinding", "kube-system")):
                with self.subTest(subject=subject, kind=kind):
                    self.setUp()
                    self.add(kind, "extra", space, subjects=[{"kind": "User", "name": "x"}, subject], **role)
                    where = f"extra in {space}" if space else "extra"
                    self.assertEqual(self.problems(), [f"{kind}/{where}: gives Argo CD more rights (cluster-admin)"])
        self.setUp()
        everybody = [{"kind": "Group", "name": "system:authenticated"}]
        self.add("ClusterRoleBinding", "system:discovery", "", subjects=everybody, roleRef={"kind": "ClusterRole", "name": "system:discovery"})
        self.add("ClusterRoleBinding", "other", "", subjects=[{"kind": "ServiceAccount", "name": "argocd-server", "namespace": "x"}], **role)
        self.add("ClusterRoleBinding", "nobody", "", **role)
        self.assertEqual(self.problems(), [])
        self.add("ClusterRoleBinding", "system:basic-user", "", subjects=everybody, **role)  # a known name with another role
        self.assertEqual(self.problems(), ["ClusterRoleBinding/system:basic-user: gives Argo CD more rights (cluster-admin)"])

    def test_pods_that_nobody_ordered(self) -> None:
        self.add("ReplicaSet", "argocd-redis-1", owner=("Deployment", "argocd-redis"))
        self.add("Pod", "argocd-redis-1-a", owner=("ReplicaSet", "argocd-redis-1"))
        self.add("Pod", "argocd-application-controller-0", owner=("StatefulSet", "argocd-application-controller"))
        self.assertEqual(self.problems(), [])
        self.add("Pod", "x")
        self.add("ReplicaSet", "y")
        self.add("Pod", "y-1", owner=("ReplicaSet", "y"))
        self.add("CronJob", "z")
        self.add("DaemonSet", "z")
        ending = "in argocd: does not belong to a workload in Git"
        self.assertEqual(self.problems(), [f"{n} {ending}" for n in ("CronJob/z", "DaemonSet/z", "Pod/x", "Pod/y-1", "ReplicaSet/y")])

    def test_secrets_and_applications_that_add_a_source(self) -> None:
        self.add("Secret", "repo-x", data={"password": "aHVudGVyMg=="})
        self.add("Application", "extra")
        self.assertEqual(self.problems(), ["Secret/repo-x in argocd: unknown to Git", "Application extra: unknown to Git"])
        reads = [call for call in self.cluster.calls if "get secret" in call]
        self.assertEqual([("jsonpath={.items[*].metadata.name}" in call or " in-cluster " in call) for call in reads], [True, True])

    def test_an_incomplete_answer_is_an_error(self) -> None:
        self.problems()
        with mock.patch.object(Cluster, "kubectl", return_value=mock.Mock(stdout="{}")), self.assertRaisesRegex(RuntimeError, "completed 1 of"):
            self.problems()

    def test_a_test_source_is_allowed_only_when_asked_for(self) -> None:
        local = source.Source(source.LOCAL_REPOSITORY, "local", "d" * 40)
        self.live += render.file("local-source.yaml")
        self.assertEqual(self.problems(), [f"{name} in argocd: unknown to Git" for name in (
            "NetworkPolicy/git-source-in", "NetworkPolicy/repo-server-to-git-source", "Service/git-source")]
            + ["Pod/git-source in argocd: does not belong to a workload in Git"])  # fmt: skip
        self.assertEqual(self.problems(local), ["AppProject eshop: missing, changed or unknown"])
        self.named("AppProject", "eshop")["spec"]["sourceRepos"] = [source.LOCAL_REPOSITORY]
        self.assertEqual(self.problems(local), [])
        self.named("NetworkPolicy", "git-source-in")["spec"]["ingress"] = [{}]
        self.assertEqual(self.problems(local), ["NetworkPolicy/git-source-in in argocd: missing or changed by hand"])


if __name__ == "__main__":
    unittest.main()
