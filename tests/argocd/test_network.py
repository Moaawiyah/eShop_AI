"""The NetworkPolicies that Argo CD applies are literally those of ADR-0027: the charts are rendered as the Applications
render them, with every values file they name. Each negative case changes a copy of the charts, like a commit would."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network
from chart_checks.render import HELM, REPO
from gitops import render, rules_apps

POLICY = """apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {{name: {name}, namespace: {namespace}}}
spec: {spec}
"""


class Applied(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.charts = self.root / HELM.relative_to(REPO)
        shutil.copytree(HELM, self.charts, symlinks=True)
        shutil.copytree(REPO / "deployment" / "docker", self.root / "deployment" / "docker")  # the charts link to files there

    def differences(self) -> list[str]:
        return network.differences([d for application in render.applications() for d in render.applied(application, self.root)])

    def replace(self, file: str, old: str, new: str) -> None:
        path = self.charts / file
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def refused(self, expected: str) -> None:
        found = self.differences()
        self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_the_applications_apply_exactly_the_agreed_policies(self) -> None:
        self.assertEqual(self.differences(), [])
        for application in render.applications():  # nothing beside the values files that were rendered above
            helm = application["spec"]["source"]["helm"]
            self.assertEqual(helm.get("valueFiles", []), rules_apps.VALUES[application["metadata"]["name"]])
            self.assertLessEqual(helm.keys(), {"releaseName", "valueFiles"})

    def test_a_policy_in_a_new_file(self) -> None:
        specs = {
            "every pod may enter": "{podSelector: {}, policyTypes: [Ingress], ingress: [{from: [{podSelector: {}}]}]}",
            "everybody may enter": "{podSelector: {}, policyTypes: [Ingress], ingress: [{}]}",
            "every namespace may enter": "{podSelector: {}, policyTypes: [Ingress], ingress: [{from: [{namespaceSelector: {}}]}]}",
            "the internet": "{podSelector: {}, policyTypes: [Egress], egress: [{to: [{ipBlock: {cidr: 0.0.0.0/0}}]}]}",
            "the internet, IPv6": "{podSelector: {}, policyTypes: [Egress], egress: [{to: [{ipBlock: {cidr: '::/0'}}]}]}",
            "harmless": "{podSelector: {}, policyTypes: [Ingress]}",
        }
        for chart in rules_apps.VALUES:
            for name, spec in specs.items():
                with self.subTest(chart=chart, name=name):
                    file = self.charts / chart / "templates" / "extra.yaml"
                    file.write_text(POLICY.format(name="extra", namespace="eshop", spec=spec), encoding="utf-8")
                    self.refused("extra: not in ADR-0027")
                    file.write_text(POLICY.format(name="all-to-dns", namespace="eshop", spec=spec), encoding="utf-8")
                    self.refused("all-to-dns: exists twice" if chart == "eshop-data" else "all-to-dns: ")
                    file.write_text(POLICY.format(name="extra", namespace="kube-system", spec=spec), encoding="utf-8")
                    self.refused("extra: in another namespace")
                    file.unlink()

    def test_the_default_deny(self) -> None:
        for chart in rules_apps.VALUES:
            with self.subTest(chart=chart):
                self.setUp()
                self.replace(f"{chart}/templates/network-policies.yaml", '{{ include "eshop.defaultDeny" . }}', "")
                self.refused(f"{chart}-default-deny: missing")
        self.setUp()
        self.replace("shared/_network.tpl", "policyTypes: [Ingress, Egress]", "policyTypes: [Ingress]")
        self.refused("eshop-app-default-deny: differs")

    def test_a_wider_rule(self) -> None:
        for expected, file, old, new in (
            ("backend-to-postgres-in: differs", "shared/_network.tpl", "from: [{podSelector: {matchLabels: {app.kubernetes.io/component: {{ .from }}}}}]", "from: [{podSelector: {}}]"),
            ("outside-to-frontend-in: differs", "eshop-app/templates/network-policies.yaml", ", except: [{{ .Values.network.podCidr | quote }}]", ""),
            ("outside-to-frontend-in: differs", "eshop-app/values-local.yaml", "10.244.0.0/16", "10.244.7.0/24"),
            ("worker-to-backend-in: not in", "eshop-app/templates/network-policies.yaml", '"from" "frontend" "to" "backend"', '"from" "worker" "to" "backend"'),
        ):  # fmt: skip
            with self.subTest(expected=expected, new=new):
                self.setUp()
                self.replace(file, old, new)
                self.refused(expected)


if __name__ == "__main__":
    unittest.main()
