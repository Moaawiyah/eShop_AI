"""Every alert explains itself, has a runbook page, and is tested firing and ending (SHOP-089, FR-DEV-016)."""

from __future__ import annotations

import re
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any

import support
from monitoring import manifests

RUNBOOKS = support.REPO / "docs" / "runbooks"
TESTS = manifests.FOLDER / "prometheus" / "tests"
WANTED = {  # FR-DEV-016 and SHOP-089, written by hand
    "TargetDown", "DependencyDown", "DatabasePoolSaturated", "WorkerStale", "HighErrorRate", "HighLatency", "AiProviderErrors",
    "DatabaseConnectionsHigh", "PodRestarting", "ScheduleOverdue", "WatchdogFinding", "MetricsSourceFailing", "WatchdogStale",
    "ImportFailed", "DeadLettersGrowing", "MonitoringPipelineFailing", "AlertingHeartbeat",
}  # fmt: skip
HEADINGS = ["## What it means", "## Trigger and end", "## Impact", "## What to do"]


def alerts() -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = manifests.config("prometheus/alerts.yml")["groups"][0]["rules"]
    return [rule for rule in rules if "alert" in rule]


class AlertTests(unittest.TestCase):
    def test_the_agreed_alerts_exist(self) -> None:
        self.assertEqual({rule["alert"] for rule in alerts()}, WANTED)

    def test_every_alert_explains_itself(self) -> None:
        for rule in alerts():
            with self.subTest(alert=rule["alert"]):
                notes = rule["annotations"]
                self.assertEqual(notes.keys(), {"summary", "description", "impact", "action", "runbook_url"})
                self.assertTrue(notes["runbook_url"].endswith(f"/docs/runbooks/{rule['alert']}.md"))
                self.assertIn(rule["labels"]["severity"], {"critical", "warning"} if rule["alert"] != "AlertingHeartbeat" else {"none"})

    def test_every_alert_has_a_page(self) -> None:
        pages = {path.stem: path.read_text(encoding="utf-8") for path in RUNBOOKS.glob("*.md") if path.stem != "README"}
        self.assertEqual(pages.keys(), WANTED)
        for name, text in pages.items():
            self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], HEADINGS, name)
            severities = {rule["labels"]["severity"] for rule in alerts() if rule["alert"] == name}
            for severity in severities:
                self.assertIn(severity, text.split("## ")[0], name)
            index = (RUNBOOKS / "README.md").read_text(encoding="utf-8")
            self.assertIn(f"]({name}.md)", index)

    def test_every_alert_is_tested_firing_and_ending(self) -> None:
        """Within one case: first in the list of what fires, later not (the heartbeat only fires)."""
        ended = set()
        for path in TESTS.glob("*.yml"):
            for case in manifests.config(f"prometheus/tests/{path.name}")["tests"]:
                seen: set[str] = set()
                for check in case.get("promql_expr_test", []):
                    if not check["expr"].startswith('ALERTS{alertstate="firing", alertname!='):
                        continue  # does not list everything that fires
                    names = set(re.findall(r'alertname="(\w+)"', str(check.get("exp_samples"))))
                    ended |= seen - names
                    seen |= names
        self.assertEqual(WANTED - ended, {"AlertingHeartbeat"})
        self.assertIn('alertname="AlertingHeartbeat"', (TESTS / "monitoring.yml").read_text(encoding="utf-8"))


class PrometheusTests(unittest.TestCase):
    """promtool of the pinned version, and proof that its tests can fail."""

    def test_settings_and_alert_tests(self) -> None:
        run = support.tool("PROMETHEUS_IMAGE", "promtool", "check", "config", "prometheus/prometheus.yml")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        files = [f"prometheus/tests/{path.name}" for path in sorted(TESTS.glob("*.yml"))]
        run = support.tool("PROMETHEUS_IMAGE", "promtool", "test", "rules", *files)
        self.assertEqual((run.returncode, (run.stdout + run.stderr).count("SUCCESS")), (0, len(files)), run.stdout + run.stderr)

    def test_a_changed_rule_fails_the_tests(self) -> None:
        text = (manifests.FOLDER / "prometheus" / "alerts.yml").read_text(encoding="utf-8")
        for name, before, after in (
            ("probes count as requests", '{route!~"/health/.*"}[5m]', "[5m]"),
            ("a first burst is not seen", "and on (job) (up{job=\"api\"} offset 5m)", "and on (job) (up{job=\"nobody\"} offset 5m)"),
            ("a target that is gone", 'or absent(up{job="api"}) == 1', ""),
            ("missing numbers look healthy", 'unless on () max(eshop_sample_ok{source="database"}) == 1', "and on () vector(0) == 1"),
            ("a missing Watchdog looks healthy", "or absent(eshop_watchdog_last_round_timestamp_seconds) == 1", ""),
            ("a stopped worker looks like one that never started", "unless on () eshop_worker_last_beat_age_seconds", ""),
            ("a retry hides a new dead letter", "eshop_jobs_dead_lettered_last_hour", "eshop_jobs_dead_letters"),
            ("only the counter of the import", 'eshop_jobs_finished_total{job_type="import_products"', 'eshop_jobs_finished_total{job_type="other"'),
            ("one idle process hides a full one", "max by (job) (eshop_db_pool", "min by (job) (eshop_db_pool"),
        ):  # fmt: skip
            with self.subTest(name), tempfile.TemporaryDirectory(dir=Path(__file__).parent) as folder:
                Path(folder).chmod(0o755)
                self.assertIn(before, text)
                (Path(folder) / "alerts.yml").write_text(text.replace(before, after), encoding="utf-8")
                shutil.copytree(TESTS, Path(folder) / "tests")
                files = [f"tests/{path.name}" for path in sorted(TESTS.glob("*.yml"))]
                run = support.tool("PROMETHEUS_IMAGE", "promtool", "test", "rules", *files, folder=Path(folder))
                self.assertIn("FAILED", run.stdout + run.stderr)
                self.assertIn("got:", run.stdout + run.stderr)  # another result, not another error


if __name__ == "__main__":
    unittest.main()
