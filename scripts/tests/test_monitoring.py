"""The commands of `scripts/cluster.sh monitoring` (SHOP-089) against a cluster that exists only in memory. The manifests
and alerts are tested in tests/monitoring; the behaviour in a real cluster needs the live run."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from monitoring import causes, manifests, proofs, rounds, stack, tracing, web

BEAT = {"labels": {"alertname": stack.HEARTBEAT, "severity": "none"}, "status": {"inhibitedBy": []}}
OUTAGE = {"labels": {"alertname": "DependencyDown", "severity": "critical", "dependency": "redis"}, "status": {"inhibitedBy": []}}
EFFECT = {"labels": {"alertname": "HighErrorRate", "severity": "critical"}, "status": {"inhibitedBy": ["x"]}}
TEXT = """apiVersion: v1
kind: ConfigMap
metadata:
  name: prometheus-config-new
  cidr: 192.0.2.1/32
"""


class FakeTarget:
    """Answers like the cluster and remembers what was asked of it."""

    cluster, port, state = "eshop-unittest", 30080, Path("/nonexistent")

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.applied: list[str] = []
        self.api = ["172.18.0.2"]
        self.deployed = {*stack.MAIN}
        self.alerts: list[dict[str, Any]] = [BEAT]
        self.down: list[str] = []
        self.silent: set[str] = set()  # programs that do not answer
        self.namespaces = {"eshop"}
        self.items: dict[str, list[str]] = {"configmaps": [], "networkpolicies": []}

    def kubectl(self, *args: str, stdin: str | None = None, check: bool = True, timeout: float = 0) -> Any:
        self.calls.append(" ".join(args))
        self.applied += [stdin] if stdin else []
        out, code = "", 0
        if args[:2] == ("get", "namespace"):
            out = args[2] if args[2] in self.namespaces else ""
        elif "get" in args and "deployment" in args:
            out = args[4] if args[4] in self.deployed else ""
        elif "exec" in args:
            if args[3].split("/")[1] in self.silent:
                code = 1
            elif "9093" in args[-1]:
                out = json.dumps(self.alerts)
            else:
                out = json.dumps({"data": {"result": [{"metric": {"job": job}} for job in self.down]}})
        return subprocess.CompletedProcess(args, code, stdout=out, stderr="")

    def get(self, kind: str, *args: str, namespace: str = "") -> dict[str, Any]:
        if kind == "secret":
            return {"data": {"GF_SECURITY_ADMIN_PASSWORD": base64.b64encode(b"hunter2-secret").decode()}}
        if kind == "endpointslices":
            return {"items": [{"endpoints": [{"addresses": self.api}]}]}
        return {"items": [{"metadata": {"name": name}} for name in self.items[kind]]}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.target: Any = FakeTarget()
        self.output = io.StringIO()
        silence = contextlib.redirect_stdout(self.output)
        silence.__enter__()
        self.addCleanup(silence.__exit__, None, None, None)
        for patch in (mock.patch.object(stack, "wait_until", lambda condition, *_: condition()),
                      mock.patch.object(manifests, "text", lambda **_: TEXT),
                      mock.patch.object(manifests, "parse", lambda _: [{"kind": "ConfigMap", "metadata": {"name": "prometheus-config-new"}}])):  # fmt: skip
            patch.start()
            self.addCleanup(patch.stop)

    def did(self, text: str) -> bool:
        return any(text in call for call in self.target.calls)


class StackTests(Base):
    def test_up_needs_the_shop_and_ends_only_when_alerting_works(self) -> None:
        self.target.namespaces = set()
        with self.assertRaisesRegex(stack.Refused, "namespace eshop does not exist"):
            stack.up(self.target)
        self.assertFalse(self.did("apply"))
        self.target.namespaces = {"eshop"}
        with mock.patch.object(stack, "secrets") as secrets:
            stack.up(self.target)
            secrets.assert_called_once()
            self.target.alerts = []
            with self.assertRaisesRegex(stack.Refused, "does not reach Alertmanager"):
                stack.up(self.target)

    def test_the_kubernetes_api_is_one_address_or_nothing_is_installed(self) -> None:
        stack.apply(self.target)
        self.assertIn("cidr: 172.18.0.2/32", self.target.applied[0])
        self.assertNotIn("192.0.2.1", self.target.applied[0])
        for addresses in ([], ["172.18.0.2", "172.18.0.3"]):
            self.target.api, self.target.applied = addresses, []
            with self.assertRaisesRegex(stack.Refused, "address of the Kubernetes API"):
                stack.apply(self.target)
            self.assertEqual(self.target.applied, [])

    def test_old_settings_are_removed_and_nothing_else(self) -> None:
        self.target.items["configmaps"] = ["prometheus-config-old", "prometheus-config-new", "jaeger-config-abc", "kube-root-ca.crt"]
        stack.apply(self.target)
        self.assertEqual([c.split()[-1] for c in self.target.calls if "delete" in c], ["prometheus-config-old"])
        self.assertTrue(all("--server-side" in c for c in self.target.calls if c.startswith("apply")))

    def test_status_names_every_reason_why_alerting_does_not_work(self) -> None:
        self.assertEqual(stack.problems(self.target), [])
        self.target.down = ["worker"]
        self.assertEqual(stack.problems(self.target), ["no metrics from worker"])
        self.target.down, self.target.alerts = [], [OUTAGE]
        self.assertIn("AlertingHeartbeat is missing", stack.problems(self.target)[0])
        self.target.silent = {"alertmanager"}
        self.assertIn("AlertingHeartbeat is missing", stack.problems(self.target)[0])
        self.target.silent = {"prometheus"}
        self.assertIn("prometheus does not answer", stack.problems(self.target)[0])
        self.target.deployed = {"prometheus"}
        self.assertIn("grafana: not installed", stack.problems(self.target))

    def test_an_alert_about_the_shop_is_shown_but_is_no_fault_of_the_monitoring(self) -> None:
        self.target.alerts = [BEAT, OUTAGE, EFFECT]
        self.assertEqual(stack.problems(self.target), [])
        lines = stack.describe(self.target)
        self.assertEqual(len(lines), 2)
        self.assertIn("left out of the mails", next(line for line in lines if "HighErrorRate" in line))

    def test_down_leaves_nothing_behind_and_does_not_touch_the_shop(self) -> None:
        stack.down(self.target)
        self.assertEqual(self.target.calls, [
            "delete namespace monitoring --ignore-not-found --wait=true",
            "delete role,rolebinding -A -l app.kubernetes.io/part-of=eshop-monitoring --ignore-not-found"])  # fmt: skip


class TracingTests(Base):
    def test_only_the_switch_of_the_application_changes(self) -> None:
        other = {"name": "image.tag", "value": "x"}
        application = {"spec": {"source": {"helm": {"parameters": [other, {"name": "tracing.enabled", "value": "true"}]}}}}
        self.assertEqual(tracing.parameters(application, on=True), [other, {"name": "tracing.enabled", "value": "true"}])
        self.assertEqual(tracing.parameters(application, on=False), [other])
        self.assertEqual(tracing.parameters({"spec": {"source": {}}}, on=False), [])

    def test_on_needs_the_monitoring_and_says_when_the_application_was_not_switched(self) -> None:
        self.assertIn("tracing.enabled=true", tracing.on(self.target))  # no Argo CD here
        self.target.deployed = set()
        with self.assertRaisesRegex(stack.Refused, "not installed"):
            tracing.on(self.target)

    def test_off_removes_exactly_the_traces(self) -> None:
        self.target.items = {"networkpolicies": ["default-deny", "backend-to-otel-collector-in", "otel-collector-to-jaeger-out"],
                             "configmaps": ["jaeger-config-1", "grafana-config-1"]}  # fmt: skip
        tracing.off(self.target)
        removed = [c.split("delete ")[1] for c in self.target.calls if "delete" in c]
        self.assertEqual(removed, ["deployment/otel-collector service/otel-collector deployment/jaeger service/jaeger --ignore-not-found",
                                   "networkpolicy backend-to-otel-collector-in", "networkpolicy otel-collector-to-jaeger-out",
                                   "configmap jaeger-config-1"])  # fmt: skip


class WebTests(Base):
    def test_pages_are_only_on_this_computer_and_the_password_is_not_shown(self) -> None:
        started: list[list[str]] = []

        def popen(command: list[str], **_: Any) -> Any:
            started.append(command)
            return mock.Mock(poll=lambda: 0 if len(started) == 3 else None)

        for tool in ("/usr/bin/pbcopy", None):
            started.clear()
            with mock.patch.object(web.subprocess, "Popen", popen), mock.patch.object(web.subprocess, "run") as run, \
                    mock.patch.object(web, "free", return_value=True), mock.patch.object(web.shutil, "which", return_value=tool), \
                    self.assertRaisesRegex(stack.Refused, "a connection ended"):  # fmt: skip
                web.serve(self.target)
            self.assertEqual(run.called, bool(tool))
            self.assertEqual([command[-2] for command in started], ["deployment/grafana", "deployment/prometheus", "deployment/alertmanager"])
            self.assertTrue(all("--address=127.0.0.1" in command for command in started))
            self.assertNotIn("hunter2", self.output.getvalue() + json.dumps(started))

    def test_a_port_in_use_stops_before_anything_starts(self) -> None:
        with mock.patch.object(web, "free", return_value=False), self.assertRaisesRegex(stack.Refused, "3001"):
            web.serve(self.target)


class ProofTests(Base):
    def test_mails_are_read_by_name(self) -> None:
        mails = ["[RESOLVED] HighLatency (catalog warning)", "[FIRING:2] TargetDown (critical)", "[FIRING:1] AlertingHeartbeat (none)"]
        self.assertEqual((rounds.about(mails, "FIRING"), rounds.about(mails, "RESOLVED")), ({"TargetDown": 1}, {"HighLatency": 1}))

    def test_every_alert_has_a_cause_or_a_reason_why_not(self) -> None:
        known = {rule["alert"] for rule in self.alerts()}
        caused = {rounds.base(name) for cause in causes.CAUSES.values() for name in cause.alerts}
        self.assertLessEqual(caused, known)
        for name in known - caused - {stack.HEARTBEAT}:
            self.assertIn(name, causes.__doc__ or "")

    def alerts(self) -> list[dict[str, Any]]:
        lines = (manifests.FOLDER / "prometheus" / "alerts.yml").read_text(encoding="utf-8").splitlines()
        return [{"alert": line.split(": ")[1]} for line in lines if line.strip().startswith("- alert: ")]

    def test_the_proofs_do_not_replace_the_monitoring_of_the_shop(self) -> None:
        with self.assertRaisesRegex(stack.Refused, "is installed for the shop"):
            proofs.prove(self.target, [], keep=False)
        self.assertFalse(self.did("delete"))


class ImageTests(unittest.TestCase):
    def test_an_image_is_loaded_once_for_each_version(self) -> None:
        """The function `missing` of cluster.sh, with a node that has every name."""
        script = (Path(__file__).resolve().parents[1] / "cluster.sh").read_text(encoding="utf-8")
        body = script[script.index("missing() {") : script.index("\n}\n", script.index("missing() {")) + 3]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "loaded-jaeger").write_text("jaegertracing/jaeger:2@sha256:1\n", encoding="utf-8")
            for docker, image, expected in ((0, "jaegertracing/jaeger:2@sha256:1", False), (0, "jaegertracing/jaeger:2@sha256:2", True),
                                            (1, "jaegertracing/jaeger:2@sha256:1", True), (0, "grafana/grafana:1@sha256:3", True)):  # fmt: skip
                run = subprocess.run(["bash", "-euc", f"docker() {{ return {docker}; }}; NODE=x STATE={folder}\n{body}\nmissing {image}"],
                                     capture_output=True, text=True, check=True)  # fmt: skip
                self.assertEqual(run.stdout.strip(), image if expected else "")


if __name__ == "__main__":
    unittest.main()
