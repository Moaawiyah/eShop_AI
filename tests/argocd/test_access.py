"""The rights of Argo CD are exactly the agreed ones, and none of them goes further than the owner's decision of 2026-12-27
(KSV-0056, docs/SECURITY.md 16.1): NetworkPolicies only in `eshop`, nothing on Secrets, roles or cluster networking."""

from __future__ import annotations

import re
import sys
import tomllib
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import security_gate
from chart_checks import services
from gitops import render, rules_access
from gitops.rules_access import ROLES, access_problems

Change = Callable[[Any], Any]
INSTALL = "deployment/argocd/install"


class Agreed(unittest.TestCase):
    """The hand-written list itself: a wider list would make every other check pass."""

    def test_nothing_goes_further_than_the_decision(self) -> None:
        self.assertEqual({space for space, _ in ROLES}, {"eshop", "argocd"})
        for (space, name), rights in ROLES.items():
            groups, resources = {right[0] for right in rights}, {right[1] for right in rights}
            self.assertNotIn("*", {part for right in rights for part in right}, name)
            self.assertNotIn("rbac.authorization.k8s.io", groups)
            self.assertFalse(
                resources & {"ingresses", "ingressclasses", "nodes", "namespaces", "serviceaccounts", "pods/exec"}, name
            )
            self.assertFalse({right[2] for right in rights} & {"impersonate", "escalate", "bind", "deletecollection"}, name)
            if space == "eshop":
                self.assertNotIn("secrets", resources, name)
            else:
                self.assertFalse(resources & {"networkpolicies", "services"}, name)
        self.assertEqual([key for key, rights in ROLES.items() if any(r[1] == "networkpolicies" and r[2] != "get" for r in rights)],
                         [("eshop", "argocd-network-policies")])  # fmt: skip

    def test_the_installation_has_exactly_these_rights(self) -> None:
        self.assertEqual(access_problems(render.installation()), [])

    def test_no_other_file_brings_rights(self) -> None:
        folders = [REPO / "deployment" / name for name in ("argocd", "helm", "kubernetes")]
        found = {str(path.relative_to(REPO)) for folder in folders for path in folder.rglob("*.yaml")
                 if "rbac.authorization.k8s.io" in path.read_text(encoding="utf-8")}  # fmt: skip
        files = ("access", "access-services", "controller-access", "server-access", "kustomization")
        self.assertEqual(found, {f"{INSTALL}/{name}.yaml" for name in files})

    def test_each_exception_covers_one_role(self) -> None:
        services = (REPO / INSTALL / "access-services.yaml").read_text(encoding="utf-8")
        self.assertIn("resources: [services]", services)
        self.assertNotIn("networkpolicies", services)
        file = (REPO / INSTALL / "access.yaml").read_text(encoding="utf-8")
        self.assertIn("resources: [networkpolicies]", file)
        self.assertNotIn("argocd-services", file)
        waivers = [
            w
            for w in security_gate.load(security_gate.DEFAULT_FILE, security_gate.date.today())[0]
            if w.kind == "misconfiguration"
        ]
        self.assertEqual([(w.id, w.scanner, w.paths, str(w.expires)) for w in waivers],
                         [("KSV-0056", "trivy", (f"{INSTALL}/{name}.yaml",), "2027-03-12") for name in ("access", "access-services")])  # fmt: skip
        for waiver in waivers:
            for limit in ("local kind cluster only", "not valid for AWS, EKS, staging or production", "Remove when", "Do not renew"):
                self.assertIn(limit, waiver.justification)

    def test_the_expiry_stays_on_the_day_that_the_owner_approved(self) -> None:
        """Condition 8 of 2026-12-28. The gate itself only refuses a day that has passed or is too far away."""
        waivers = [w for w in security_gate.load(security_gate.DEFAULT_FILE, security_gate.date.today())[0] if w.id == "KSV-0056"]
        self.assertEqual({w.paths: w.expires for w in waivers},
                         {(f"{INSTALL}/{name}.yaml",): security_gate.date(2027, 3, 12) for name in ("access", "access-services")})  # fmt: skip

    def test_nobody_may_delete_a_service_or_touch_the_rules_of_the_api_server(self) -> None:
        everything = {right[:3] for rights in ROLES.values() for right in rights}
        self.assertEqual({verb for group, kind, verb in everything if (group, kind) == ("", "services")},
                         {"get", "list", "watch", "create", "patch"})  # fmt: skip
        self.assertFalse([right for right in everything if right[0] in ("admissionregistration.k8s.io", "discovery.k8s.io")
                          or right[1] == "endpoints"])  # fmt: skip


class Broken(unittest.TestCase):
    def noticed(self, kind: str, name: str, expected: str, change: Change) -> None:
        documents = render.installation()
        change(next(d for d in documents if (d["kind"], d["metadata"]["name"]) == (kind, name)))
        found = access_problems(documents)
        self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_every_other_right_is_noticed(self) -> None:
        def rule(group: str, resource: str, *verbs: str, **more: Any) -> Change:
            return lambda role: role["rules"].append(
                {"apiGroups": [group], "resources": [resource], "verbs": list(verbs), **more}
            )

        rbac = "rbac.authorization.k8s.io"
        for _, name in ROLES:
            for expected, change in (
                ("secrets delete", rule("", "secrets", "delete")), ("* * *", rule("*", "*", "*")),
                (f"{rbac} rolebindings create", rule(rbac, "rolebindings", "create")),
                ("networking.k8s.io ingresses create", rule("networking.k8s.io", "ingresses", "create")),
                ("persistentvolumeclaims delete", rule("", "persistentvolumeclaims", "delete")),
                ("other rights", rule("extensions", "networkpolicies", "get")),
                ("other rights", rule("", "secrets", "patch", resourceNames=["postgres-secrets"])),
                ("? ? ? ?", lambda role: role["rules"].append({"nonResourceURLs": ["*"], "verbs": ["get"]})),
                ("other rights", lambda role: role["rules"].pop()),
                ("Role: more or fewer", lambda role: role["metadata"].update(namespace="kube-system")),
                ("ClusterRole: more or fewer", lambda role: role.update(kind="ClusterRole")),
            ):  # fmt: skip
                with self.subTest(name=name, expected=expected):
                    self.noticed("Role", name, expected, change)

    def test_every_other_binding_is_noticed(self) -> None:
        for _, name in ROLES:
            for expected, change in (
                ("another role or account", lambda b: b["subjects"].append({"kind": "Group", "name": "system:authenticated"})),
                ("another role or account", lambda b: b["subjects"][0].update(namespace="default")),
                ("another role or account", lambda b: b["roleRef"].update(kind="ClusterRole", name="cluster-admin")),
                ("RoleBinding: more or fewer", lambda b: b["metadata"].update(namespace="kube-system")),
                ("ClusterRoleBinding: more or fewer", lambda b: b.update(kind="ClusterRoleBinding")),
            ):
                with self.subTest(name=name, expected=expected):
                    self.noticed("RoleBinding", name, expected, change)

    def test_a_second_role_with_the_same_name_is_noticed(self) -> None:
        documents = render.installation()
        documents.append(next(d for d in documents if d["metadata"]["name"] == "argocd-view" and d["kind"] == "Role"))
        self.assertIn("Role: more or fewer than agreed", access_problems(documents))
        self.assertEqual(set(rules_access.ACCOUNTS.values()), {rules_access.CONTROLLER, rules_access.SERVER})


class Texts(unittest.TestCase):
    def test_the_accepted_risk_names_every_service(self) -> None:
        """Whoever approves a new Service also has to look at the exception that lets Argo CD change it."""
        exceptions = tomllib.loads((REPO / "security" / "exceptions.toml").read_text(encoding="utf-8"))["exceptions"]
        path = "deployment/argocd/install/access-services.yaml"
        reason = next(e["justification"] for e in exceptions if e.get("paths") == [path])
        row = next(line for line in (REPO / "docs" / "SECURITY.md").read_text(encoding="utf-8").splitlines() if line.startswith("| Argo CD may change Services"))
        for text in (reason.split("(")[1].split(";")[0], row):
            named = set(re.findall(r"[a-z]+(?:-metrics)?", text))
            self.assertEqual(services.expected().keys() - named, set())
        self.assertIn("eight Services", reason)
        self.assertIn("exactly these three: backend-metrics, worker-metrics and watchdog-metrics", reason)
        for text in (reason, row):
            self.assertIn("2026-12-28", text)  # the day on which the owner approved the last three
        self.assertEqual(len(services.expected()), 8)


if __name__ == "__main__":
    unittest.main()
