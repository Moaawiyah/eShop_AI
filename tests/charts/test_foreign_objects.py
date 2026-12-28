"""Nothing can be added to the charts, or hidden from these checks, without a finding (SHOP-086). Needs Helm."""

from __future__ import annotations

import copy
import shutil
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import inventory, network, render, rules, services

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
            ("start or stop", first(lambda c: c.update(lifecycle={"postStart": {"exec": {"command": ["sh", "-c", "env"]}}}))),
            ("start or stop", first(lambda c: c.update(lifecycle={"preStop": {"exec": {"command": ["sh", "-c", "env"]}}}))),
            ("other security settings", lambda p: p["securityContext"].update(supplementalGroups=[0])),
            ("other security settings", lambda p: p["securityContext"].update(sysctls=[{"name": "net.ipv4.ip_forward", "value": "1"}])),
            ("other security settings", lambda p: p["securityContext"].update(appArmorProfile={"type": "Unconfined"})),
            ("other security settings", lambda p: p["securityContext"].update(fsGroup=0)),
            ("container setting", first(lambda c: c.update(volumeDevices=[]))),
        ]
        for name in rules.USERS:
            for number, (expected, change) in enumerate(cases):
                with self.subTest(name=name, number=number, expected=expected):
                    self.setUp()
                    change(self.pod(name))
                    self.noticed(expected)

    def test_volumes_with_another_content(self) -> None:
        for change in ({"volumeName": "pv-of-postgres"}, {"dataSource": {"kind": "PersistentVolumeClaim", "name": "data-postgres-0"}},
                       {"dataSourceRef": {"kind": "VolumeSnapshot", "name": "x"}}, {"accessModes": ["ReadWriteMany"]},
                       {"volumeMode": "Block"}, {"selector": {}}):  # fmt: skip
            with self.subTest(change=change):
                self.setUp()
                self.find("PersistentVolumeClaim", "media")["spec"].update(change)
                self.noticed("media: takes another volume or its content")
                self.setUp()
                self.find("StatefulSet", "postgres")["spec"]["volumeClaimTemplates"][0]["spec"].update(change)
                self.noticed("postgres: takes another volume or its content")

    def test_settings_that_decide_about_security(self) -> None:
        cases = [("frontend", "TRUSTED_PROXY_ADDRESSES", "0.0.0.0/0"), ("frontend", "BACKEND_INTERNAL_URL", "http://example.test"),
                 ("backend", "ALLOWED_ORIGINS", "*"), ("backend", "APP_PUBLIC_URL", "http://example.test"),
                 ("backend", "LLM_PROVIDER", "openai"), ("backend", "FORWARDED_ALLOW_IPS", "*"), ("backend", "ADMIN_MFA_REQUIRED", "false"),
                 ("backend", "POSTGRES_USER", "postgres"),
                 ("backend", "TRACING_ENABLED", "true"), ("backend", "METRICS_PORT", "8000"), ("watchdog", "WATCHDOG_API_URL", "http://backend:8000"),
                 ("watchdog", "WATCHDOG_POSTGRES_USER", "eshop_app"), ("watchdog", "WATCHDOG_REDIS_USER", "eshop_app"),
                 ("worker", "MAIL_CATCHER_HOST", "mail.example.test"),
                 ("migrate", "MIGRATION_ALLOW_NEWER_DATABASE", "false"),
                 *((name, "POSTGRES_HOST", "db.example.test") for name in ("backend", "worker", "migrate")),
                 *((name, key, value) for name in ("backend", "worker") for key, value in (
                     ("REDIS_HOST", "example.test"), ("LANGSMITH_TRACING", "true"), ("STORAGE_ADAPTER", "s3")))]  # fmt: skip
        for name, key, value in cases:
            with self.subTest(name=name, key=key):
                self.setUp()
                next(e for e in self.pod(name)["containers"][0]["env"] if e["name"] == key)["value"] = value
                self.noticed(f"{name}: {key} is not")
        for key in ("RATE_LIMIT_ENABLED", "RATE_LIMIT_SIGN_IN_PER_MINUTE", "LLM_API_URL"):
            self.setUp()
            self.pod("backend")["containers"][0]["env"].append({"name": key, "value": "0"})
            self.noticed(f"backend: settings differ from the approved ones ({key})")

    def test_all_our_images_come_from_one_commit(self) -> None:
        self.pod("frontend")["containers"][0]["image"] = "eshop-local/frontend:fedcba987654"
        self.noticed("images are from different commits")

    def test_annotations_of_argo_cd_are_exactly_the_approved_ones(self) -> None:
        self.assertEqual(rules.problems(self.data, self.app, inventory.ARGO_CD), [])
        everything = [f"{kind} {name}: annotations differ" for kind, name in inventory.ARGO_CD]
        self.assertEqual(sorted(rules.problems(self.data, self.app, {})), sorted(everything))  # none without approval
        for document in self.data + self.app:
            if (document["kind"], document["metadata"]["name"]) in inventory.ARGO_CD:
                del document["metadata"]["annotations"]["argocd.argoproj.io/sync-options"]
        self.noticed(*everything)  # approved means required
        for more in ({"argocd.argoproj.io/hook": "PreSync"}, {"argocd.argoproj.io/sync-options": "Force=true"}):
            self.setUp()
            next(d for d in self.app if d["metadata"]["name"] == "worker")["metadata"]["annotations"] = more
            self.noticed("Deployment worker: annotations differ")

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


if __name__ == "__main__":
    unittest.main()
