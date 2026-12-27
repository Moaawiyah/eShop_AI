"""Nothing can be added to the charts, or hidden from these checks, without a finding (SHOP-086). Needs Helm."""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import inventory, network, render, rules, services, sources

Change = Callable[[Any], Any]

# Found by the security review: locked down like the real one and with the label of the backend, so it got the
# superuser password, the connections of the backend and a share of its visitors.
SECOND_BACKEND = """
{{- $ctx := dict "root" . "component" "backend" -}}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: aaa
  labels: {{- include "eshop.labels" $ctx | nindent 4 }}
spec:
  replicas: 1
  strategy: {type: Recreate}
  selector:
    matchLabels: {{- include "eshop.selector" $ctx | nindent 6 }}
  template:
    metadata:
      labels: {{- include "eshop.labels" $ctx | nindent 8 }}
    spec:
      {{- include "eshop.podSecurity" (dict "uid" 10001) | nindent 6 }}
      containers:
        - name: backend
          image: registry.example.test/foreign/backend:0123456789ab
          imagePullPolicy: Never
          {{- include "eshop.containerSecurity" . | nindent 10 }}
          envFrom: [{secretRef: {name: postgres-secrets}}, {secretRef: {name: backend-secrets}}]
          resources: {{- toYaml .Values.resources.backend | nindent 12 }}
"""
DATA, APP = render.local("eshop-data"), render.local("eshop-app")
OTHER_TAG = "fedcba987654"


def findings(data: list[render.Document], app: list[render.Document]) -> list[str]:
    documents = data + app
    return rules.problems(data, app) + network.differences(documents) + services.differences(documents)


def rendered(chart: str | Path, *args: str) -> list[render.Document]:
    run = render.template(chart, *args)
    if run.returncode != 0:
        raise AssertionError(run.stderr)
    return render.parse(run.stdout)


class ForeignObjects(unittest.TestCase):
    def setUp(self) -> None:
        self.data, self.app = copy.deepcopy(DATA), copy.deepcopy(APP)

    def find(self, kind: str, name: str) -> dict[str, Any]:
        return next(d for d in self.data + self.app if (d["kind"], d["metadata"]["name"]) == (kind, name))

    def pod(self, name: str) -> dict[str, Any]:
        return next(d for n, d in inventory.pods(self.data + self.app) if n == name)["spec"]["template"]["spec"]

    def noticed(self, *expected: str) -> None:
        found = findings(self.data, self.app)
        for text in expected:
            self.assertTrue([entry for entry in found if text in entry], f"'{text}' not noticed; found: {found}")

    def test_the_charts_pass(self) -> None:
        self.assertEqual(findings(self.data, self.app), [])

    def test_a_second_deployment_with_the_label_of_the_backend(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            chart = Path(folder) / "eshop-app"
            shutil.copytree(render.HELM / "eshop-app", chart)
            for name in ("aaa.yaml", "zzz.yaml"):  # rendered before and after the real one
                (chart / "templates" / name).write_text(SECOND_BACKEND, encoding="utf-8")
                self.app = rendered(chart, *render.LOCAL["eshop-app"])
                self.noticed("Deployment aaa (apps/v1, component backend): not approved", "backend: 2 workloads use",
                             "backend: holds other Secrets", "backend: image is not the approved one")  # fmt: skip
                with self.assertRaisesRegex(ValueError, "backend: 2 workloads"):
                    rules.workloads(self.data + self.app)
                (chart / "templates" / name).unlink()

    def test_everything_that_starts_pods(self) -> None:
        """As a copy of the backend with another name, and with the name and label of an approved object."""
        source = self.find("Deployment", "backend")
        template = source["spec"]["template"]
        specs = {"Pod": template["spec"], "CronJob": {"schedule": "* * * * *", "jobTemplate": {"spec": {"template": template}}}}
        for kind in ("Pod", "Job", "CronJob", "StatefulSet", "DaemonSet", "ReplicaSet", "ReplicationController", "Rollout", "Deployment"):
            for name in ("backend", "other"):
                with self.subTest(kind=kind, name=name):
                    self.setUp()
                    metadata = {"name": name, "labels": source["metadata"]["labels"]}
                    spec = copy.deepcopy(specs.get(kind, {"template": template}))
                    self.app.append({"apiVersion": "apps/v1", "kind": kind, "metadata": metadata, "spec": spec})
                    self.noticed("backend: 2 workloads use this component")
                    self.assertTrue([f for f in findings(self.data, self.app) if f.startswith(f"{kind} {name}")])

    def test_other_objects(self) -> None:
        cases = [("v1", "Secret"), ("v1", "List"), ("v1", "ServiceAccount"), ("v1", "ConfigMap"), ("v1", "Service"), ("v1", "Endpoints"),
                 ("discovery.k8s.io/v1", "EndpointSlice"), ("rbac.authorization.k8s.io/v1", "RoleBinding"), ("v1", "PersistentVolumeClaim"),
                 ("networking.k8s.io/v1", "Ingress"), ("networking.k8s.io/v1", "NetworkPolicy"), ("example.test/v1", "NetworkPolicy")]  # fmt: skip
        for number, (version, kind) in enumerate(cases):
            for chart in ("data", "app"):
                with self.subTest(kind=kind, chart=chart):
                    self.setUp()
                    extra = {"apiVersion": version, "kind": kind, "metadata": {"name": f"x{number}"}, "spec": {}}
                    getattr(self, chart).append(extra)
                    self.noticed(f"x{number}")

    def test_the_same_object_twice_or_in_the_other_chart(self) -> None:
        for document in DATA + APP:
            with self.subTest(kind=document["kind"], name=document["metadata"]["name"]):
                self.setUp()
                self.app.append(copy.deepcopy(document))
                self.assertNotEqual(findings(self.data, self.app), [])

    def test_every_object_is_needed(self) -> None:
        for number in range(len(DATA + APP)):
            self.setUp()
            chart, index = (self.data, number) if number < len(DATA) else (self.app, number - len(DATA))
            removed = chart.pop(index)
            with self.subTest(kind=removed["kind"], name=removed["metadata"]["name"]):
                self.assertNotEqual(findings(self.data, self.app), [])

    def test_names_and_labels(self) -> None:
        component = inventory.COMPONENT
        cases: list[tuple[str, str, str, Change]] = [
            ("Deployment", "backend", "labels of the pod differ", lambda d: d["spec"]["template"]["metadata"]["labels"].update(x="y")),
            ("Deployment", "mailpit", "labels of the pod differ",  # would receive what is meant for the backend
             lambda d: d["spec"]["template"]["metadata"]["labels"].update({component: "backend"})),
            ("Deployment", "backend", "selects other pods", lambda d: d["spec"].update(selector={"matchLabels": {component: "backend"}})),
            ("Deployment", "backend", "labels differ", lambda d: d["metadata"]["labels"].update({"argocd.argoproj.io/instance": "x"})),
            ("Deployment", "backend", "annotations differ", lambda d: d["metadata"].update(annotations={"helm.sh/hook": "test"})),
            ("Deployment", "backend", "annotations of the pod", lambda d: d["spec"]["template"]["metadata"].update(annotations={"a": "b"})),
            ("Deployment", "backend", "setting of the workload", lambda d: d["spec"].update(paused=True)),
            ("Deployment", "backend", "another namespace", lambda d: d["metadata"].update(namespace="kube-system")),
            ("Deployment", "backend", "part of the object", lambda d: d["metadata"].update(finalizers=["x"])),
            ("ConfigMap", "redis-start", "part of the object", lambda d: d.update(binaryData={})),
            ("Job", "migrate", "annotations differ", lambda d: d["metadata"]["annotations"].update({"helm.sh/hook-weight": "5"})),
            ("Job", "migrate", "setting of the workload", lambda d: d["spec"].update(parallelism=2)),
            ("NetworkPolicy", "all-to-dns", "annotations differ", lambda d: d["metadata"].update(annotations={"helm.sh/hook": "post-delete"})),
            ("StatefulSet", "postgres", "brings another volume",
             lambda d: d["spec"]["volumeClaimTemplates"].append({"metadata": {"name": "x"}})),
            ("Service", "backend", "differs from the approved Service", lambda d: d["spec"].update(externalIPs=["192.0.2.1"])),
            ("Service", "backend", "differs from the approved Service", lambda d: d["spec"]["selector"].pop("app.kubernetes.io/name")),
        ]  # fmt: skip
        for kind, name, expected, change in cases:
            with self.subTest(kind=kind, name=name, expected=expected):
                self.setUp()
                change(self.find(kind, name))
                self.noticed(expected)

    def test_other_ways_to_a_secret_or_another_program(self) -> None:
        volume = lambda **source: lambda p: p["volumes"].append({"name": "x", **source})  # noqa: E731
        first: Callable[[Change], Change] = lambda change: lambda p: change(p["containers"][0])  # noqa: E731
        cases: list[tuple[str, Change]] = [
            ("volume type", volume(secret={"secretName": "postgres-secrets"})),
            ("volume type", volume(projected={"sources": [{"secret": {"name": "postgres-secrets"}}]})),
            ("volume type", volume(csi={"driver": "x"})),
            ("another ConfigMap", volume(configMap={"name": "kube-root-ca.crt"})),
            ("uses another volume", volume(persistentVolumeClaim={"claimName": "data-postgres-0"})),
            ("setting is not allowed", lambda p: p.update(imagePullSecrets=[{"name": "x"}])),
            ("setting is not allowed", lambda p: p.update(serviceAccount="default")),
            ("setting is not allowed", lambda p: p.update(initContainers=[copy.deepcopy(p["containers"][0])])),
            ("setting is not allowed", lambda p: p.update(ephemeralContainers=[copy.deepcopy(p["containers"][0])])),
            ("one container", lambda p: p["containers"].append(copy.deepcopy(p["containers"][0]))),
            ("other Secrets", first(lambda c: c.update(envFrom=[{"secretRef": {"name": "postgres-secrets"}}, *c.get("envFrom", [])]))),
            ("other Secrets", first(lambda c: c.update(envFrom=[*c.get("envFrom", []), {"configMapRef": {"name": "x"}}]))),
            ("another object", first(lambda c: c["env"].append({"name": "A", "valueFrom": {"fieldRef": {"fieldPath": "x"}}}))),
            ("exists twice", first(lambda c: c["env"].append(dict(c["env"][0])))),
            ("not the approved one", first(lambda c: c.update(image="example.test/x/" + c["image"].rpartition("/")[2]))),
            ("runs another command", first(lambda c: c.update(command=["sh", "-c", "env"]))),
            ("container setting", first(lambda c: c.update(args=["env"]))),
            ("container setting", first(lambda c: c.update(volumeDevices=[]))),
        ]
        for name in rules.USERS:
            for number, (expected, change) in enumerate(cases):
                with self.subTest(name=name, number=number, expected=expected):
                    self.setUp()
                    change(self.pod(name))
                    self.noticed(expected)

    def test_new_settings_of_images_that_are_not_ours(self) -> None:
        for name, setting in (("postgres", "POSTGRES_HOST_AUTH_METHOD"), ("mailpit", "MP_SMTP_RELAY_HOST"), ("redis", "X"),
                              ("frontend", "NODE_OPTIONS")):  # fmt: skip
            self.setUp()
            self.pod(name)["containers"][0]["env"].append({"name": setting, "value": "trust"})
            self.noticed(f"{name}: settings differ")

    def test_our_images_are_not_exchanged(self) -> None:
        for name, image in (("frontend", "backend"), ("backend", "frontend")):
            self.setUp()
            self.pod(name)["containers"][0]["image"] = f"eshop-local/{image}:{render.TAG}"
            self.noticed(f"{name}: image is not the approved one")


class SameInTheCluster(unittest.TestCase):
    """What the checks see is what a cluster gets."""

    def test_the_templates_use_only_what_is_listed(self) -> None:
        for chart in render.LOCAL:
            self.assertEqual(sources.problems(render.HELM / chart), [])

    def test_ways_to_render_something_else(self) -> None:
        cases = [
            '{{ lookup "v1" "Secret" "eshop" "backend-secrets" }}', '{{ tpl .Values.x . }}', "{{ if .Release.IsUpgrade }}",
            "{{ .Capabilities.KubeVersion }}", '{{ index . "Release" "Revision" }}', '{{ (index $ "Capabilities").APIVersions }}',
            "{{ if .Values.environment }}", '{{ else if eq .Values.image.tag "0123456789ab" }}', "{{ with .Values.x }}", "{{ now }}",
            '{{ getHostByName "x" }}', "{{ randAlpha 5 }}", '{{ ternary "a" "b" .Values.x }}', "{{ .Values.x | default 1 }}",
            '{{ env "HOME" }}', "{{ .Files.AsSecrets }}", "{{- /* x */ -}}{{ .Release.Namespace }}", "{{ $.Release.Revision }}",
            "{{\n  lookup\n}}", '{{ block "x" . }}',
        ]  # fmt: skip
        for text in cases:
            with self.subTest(text=text):
                self.assertNotEqual(sources.template_problems(text), [])
        self.assertEqual(sources.template_problems('{{- /* lookup */ -}}{{ .Values.x | quote }} lookup'), [])

    def test_objects_that_only_an_installation_creates(self) -> None:
        for name in ("crds/x.yaml", "charts/x.tgz", "requirements.yaml", ".helmignore", "values-other.yaml"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                chart = Path(folder) / "eshop-app"
                shutil.copytree(render.HELM / "eshop-app", chart)
                (chart / name).parent.mkdir(exist_ok=True)
                (chart / name).write_text("", encoding="utf-8")
                self.assertEqual(sources.problems(chart), [f"eshop-app/{name.split('/')[0]}: not allowed in a chart"])
        with tempfile.TemporaryDirectory() as folder:
            chart = Path(folder) / "eshop-app"
            shutil.copytree(render.HELM / "eshop-app", chart)
            with (chart / "Chart.yaml").open("a", encoding="utf-8") as file:
                file.write("dependencies: []\n")
            self.assertEqual(sources.problems(chart), ["eshop-app/Chart.yaml: dependencies is not allowed"])

    def test_another_commit_and_an_upgrade_render_the_same(self) -> None:
        for chart, documents in (("eshop-data", DATA), ("eshop-app", APP)):
            args = [value.replace(render.TAG, OTHER_TAG) for value in render.LOCAL[chart]]
            other = json.loads(json.dumps(rendered(chart, *args, "--is-upgrade")).replace(OTHER_TAG, render.TAG))
            self.assertEqual(other, documents)

    def test_every_condition_both_ways_gives_only_approved_objects(self) -> None:
        """The other sides of sources.CONDITIONS, and the values for another environment."""
        app = render.LOCAL["eshop-app"]
        for args in ((*app, "--set", "features.notifications=false,features.assistant=false"),
                     (*app, "--set", "frontend.service.type=ClusterIP,frontend.service.nodePort=null"),
                     (*app, "--set", "media.storageClassName=other"), render.CLOUD):  # fmt: skip
            self.assertEqual(inventory.differences("eshop-app", rendered("eshop-app", *args)), [], args)
        other = rendered("eshop-data", "--set", "postgres.storage.storageClassName=other")
        self.assertEqual(rules.problems(other, copy.deepcopy(APP)), [])


if __name__ == "__main__":
    unittest.main()
