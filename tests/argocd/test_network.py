"""The NetworkPolicies that Argo CD applies are literally those of ADR-0027: the charts are rendered as the Applications
render them, with every values file they name. Each negative case changes a copy of the charts, like a commit would."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network, services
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
        documents = [d for application in render.applications() for d in render.applied(application, self.root)]
        return network.differences(documents) + services.differences(documents) + rules_apps.object_problems(documents)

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

    def test_another_service(self) -> None:
        backend, ports = "eshop-app/templates/backend.yaml", "ports: [{name: http, port: 8000, targetPort: 8000}]"
        for old, new in (
            (ports, ports.replace("port: 8000,", "port: 8001,")),
            (ports, ports.replace("targetPort: 8000", "targetPort: 9100")),
            (ports, f"{ports}\n  type: LoadBalancer"),
            (ports, f"{ports}\n  externalIPs: [203.0.113.7]"),
            (ports, f"{ports}\n  clusterIP: None"),
            ('selector: {{- include "eshop.selector" $ctx | nindent 4 }}\n  ports', "selector: {app.kubernetes.io/component: postgres}\n  ports"),
        ):  # fmt: skip
            with self.subTest(new=new):
                self.setUp()
                self.replace(backend, old, new)
                self.refused("backend: differs from the approved Service")
        self.setUp()
        extra = "apiVersion: v1\nkind: Service\nmetadata: {name: extra, namespace: kube-system}\nspec: {ports: [{port: 80}]}\n"
        (self.charts / "eshop-data" / "templates" / "extra.yaml").write_text(extra, encoding="utf-8")
        for expected in ("more or fewer", "extra: differs", "extra: in another namespace"):
            self.refused(expected)

    def test_a_second_workload(self) -> None:
        """With the label of the database it would receive its visitors, with that of the worker its connections."""
        template = """apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: eshop}}
spec:
  selector: {{matchLabels: {{x: y}}}}
  template: {{metadata: {{labels: {{x: y, app.kubernetes.io/component: {label}}}}}, spec: {{containers: []}}}}
"""
        for name, label, expected in (("extra", "postgres", "Deployment/extra: not an agreed object"),
                                      ("extra", "worker", "Deployment/extra: its pods have the label of another one"),
                                      ("worker", "worker", "Deployment/worker: exists twice")):  # fmt: skip
            with self.subTest(name=name, label=label):
                self.setUp()
                file = self.charts / "eshop-app" / "templates" / "extra.yaml"
                file.write_text(template.format(name=name, label=label), encoding="utf-8")
                self.refused(expected)
        self.setUp()
        self.replace("eshop-app/templates/frontend.yaml", "kind: Deployment", "kind: ReplicaSet")
        self.refused("Deployment/frontend: missing")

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
