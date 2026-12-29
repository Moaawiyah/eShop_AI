"""What the filter of the Collector lets through (SHOP-089): the real settings in the pinned Collector get a trace with a
marker in every place where a text fits. Only the exporter is another one: it writes to the log instead of to Jaeger."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Any

import support
from monitoring import manifests

SETTINGS = manifests.FOLDER / "tracing" / "collector.yaml"
EXPORTER = ("exporters: [otlp_grpc/jaeger]", "exporters: [debug]")
DEBUG = ("exporters:\n  otlp_grpc", "exporters:\n  debug: {verbosity: detailed}\n  otlp_grpc")
TRACE, SPAN = "5b8efff798038103d269b633813fc60c", "eee19b7ec3c1b174"


def attribute(name: str, value: str) -> dict[str, Any]:
    return {"key": name, "value": {"stringValue": value}}


def span(name: str, **more: Any) -> dict[str, Any]:
    return {"traceId": TRACE, "spanId": SPAN, "name": name, "kind": 2, "startTimeUnixNano": "1", "endTimeUnixNano": "2", **more}


def trace() -> dict[str, Any]:
    """`good-*` belongs to the list; every `marker-*` could be personal data."""
    full = span(
        "good-span",
        traceState="state=marker-state",
        attributes=[attribute("http.route", "good-route"), attribute("user.email", "marker-span")],
        status={"code": 2, "message": "marker-status"},
        events=[{"timeUnixNano": "1", "name": "marker-event-name", "attributes": [attribute("exception.message", "marker-event")]}],
    )
    link = {"traceId": TRACE, "spanId": SPAN, "traceState": "state=marker-link-state", "attributes": [attribute("user.email", "marker-link")]}
    return {"resourceSpans": [{
        "resource": {"attributes": [attribute("service.name", "good-service"), attribute("host.name", "marker-resource")]},
        "scopeSpans": [{"scope": {"name": "good-scope", "attributes": [attribute("user.email", "marker-scope")]},
                        "spans": [full, span("linked-span", links=[link])]}]}]}  # fmt: skip


class FilterTests(unittest.TestCase):
    def passed(self, settings: str) -> str:
        """Everything that the Collector would send on."""
        for before, after in (EXPORTER, DEBUG):
            self.assertEqual(settings.count(before), 1)
            settings = settings.replace(before, after)
        folder = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        Path(folder.name).chmod(0o755)
        (Path(folder.name) / "collector.yaml").write_text(settings, encoding="utf-8")
        name = f"eshop-trace-test-{uuid.uuid4().hex[:8]}"
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", "-v", name], capture_output=True, check=False)
        subprocess.run(["docker", "run", "-d", "--name", name, "--network=none", "--read-only", "--cap-drop=ALL", "--memory=128m",
                        "-v", f"{folder.name}:/etc/otelcol:ro", support.pins()["OTEL_COLLECTOR_IMAGE"], "--config=/etc/otelcol/collector.yaml"],
                       capture_output=True, check=True, timeout=120)  # fmt: skip
        # The Collector has no shell, so another pinned image asks, inside the same network without a way out.
        ask = ["docker", "run", "--rm", f"--network=container:{name}", "--read-only", "--cap-drop=ALL", "--entrypoint=wget",
               support.pins()["MAILPIT_IMAGE"], "-qO-", "-T", "5", "--header=Content-Type: application/json",
               f"--post-data={json.dumps(trace())}", "http://127.0.0.1:4318/v1/traces"]  # fmt: skip
        for _ in range(30):
            sent = subprocess.run(ask, capture_output=True, text=True, check=False, timeout=60)
            if sent.returncode == 0:
                break
            time.sleep(0.5)
        self.assertEqual(sent.returncode, 0, sent.stderr)
        for _ in range(20):
            log = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=True, timeout=60)
            if "good-span" in log.stdout + log.stderr:
                break
            time.sleep(0.5)
        return log.stdout + log.stderr

    def test_only_what_is_on_the_list_is_sent_on(self) -> None:
        found = self.passed(SETTINGS.read_text(encoding="utf-8"))
        for wanted in ("good-service", "good-scope", "good-span", "linked-span", "good-route"):
            self.assertIn(wanted, found)
        self.assertEqual([word for word in ("resource", "scope", "span", "status", "state", "event", "event-name", "link", "link-state")
                          if f"marker-{word}" in found], [])  # fmt: skip


if __name__ == "__main__":
    unittest.main()
