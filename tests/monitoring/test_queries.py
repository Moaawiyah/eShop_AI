"""Alerts and dashboards use only metrics, labels and values that exist (SHOP-089), and no label that names a person."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any

import support
from monitoring import contract, manifests

DASHBOARDS = manifests.FOLDER / "grafana" / "dashboards"
TITLES = ["1 Application overview", "2 Kubernetes workloads", "3 API latency and errors", "4 Database and Redis",
          "5 Workers and imports", "6 Assistant and Gatekeeper", "7 Watchdog and incidents"]  # fmt: skip
STATUS = frozenset({"1xx", "2xx", "3xx", "4xx", "5xx"})
METRICS: dict[str, contract.Labels] = {**contract.OTHERS, **contract.application(),
                                       "eshop:http_requests:increase5m": {"status_class": STATUS}, "eshop:watchdog:working": {}}  # fmt: skip


def dashboards() -> list[dict[str, Any]]:
    return sorted((json.loads(path.read_text(encoding="utf-8")) for path in DASHBOARDS.glob("*.json")), key=lambda d: d["title"])


def rules() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = manifests.config("prometheus/alerts.yml")["groups"][0]["rules"]
    return found


def panels() -> list[tuple[str, dict[str, Any]]]:
    return [(d["title"], p) for d in dashboards() for p in d["panels"]]


class QueryTests(unittest.TestCase):
    def test_alerts_use_the_contract(self) -> None:
        for rule in rules():
            self.assertEqual(contract.problems(rule["expr"], METRICS), [], rule.get("alert"))
        self.assertEqual({rule["record"] for rule in rules() if "record" in rule}, {"eshop:http_requests:increase5m", "eshop:watchdog:working"})

    def test_two_panels_that_were_wrong(self) -> None:
        """A finished migration is not a container that is not ready, and an import can fail without the counter of the imports."""
        shown = {panel["title"]: panel["targets"][0]["expr"] for _, panel in panels()}
        self.assertIn('unless on (namespace, pod) kube_pod_status_phase{phase=~"Succeeded|Failed"} == 1', shown["Containers not ready"])
        for counter in ("eshop_imports_total", "eshop_jobs_finished_total"):
            self.assertIn(counter, shown["Failed imports"])

    def test_dashboards_use_the_contract(self) -> None:
        for title, panel in panels():
            for target in panel["targets"]:
                with self.subTest(dashboard=title, panel=panel["title"]):
                    self.assertEqual(contract.problems(target["expr"], METRICS), [])
                    shown = set(re.findall(r"\{\{(\w+)\}\}", target["legendFormat"]))
                    self.assertLessEqual(shown, contract.used(target["expr"])[1], "a label that the query drops")

    def test_what_kube_state_metrics_exports_is_what_is_used(self) -> None:
        arguments = " ".join(next(d for d in manifests.documents() if (d["kind"], d["metadata"]["name"]) == ("Deployment", "kube-state-metrics"))
                             ["spec"]["template"]["spec"]["containers"][0]["args"])  # fmt: skip
        exported = set(re.findall(r"kube_\w+", arguments))
        queries = [r["expr"] for r in rules()] + [t["expr"] for _, p in panels() for t in p["targets"]]
        self.assertEqual(exported, {name for query in queries for name in contract.used(query)[0] if name.startswith("kube_")})

    def test_the_check_notices_every_kind_of_mistake(self) -> None:
        for query, expected in (
            ("rate(eshop_http_request_total[5m])", "unknown metric eshop_http_request_total"),
            ('eshop_http_requests_total{status="5xx"}', "eshop_http_requests_total has no label status"),
            ('eshop_http_requests_total{status_class="500"}', "eshop_http_requests_total: status_class is never 500"),
            ('eshop_llm_requests_total{outcome!~"ok|canceled"}', "eshop_llm_requests_total: outcome is never canceled"),
            ("sum by (path) (eshop_http_requests_total)", "nothing has the label path"),
            ("a + on (user) b", "unknown metric a"),
            ('eshop_http_request_duration_seconds_bucket{le="0.35"}', "eshop_http_request_duration_seconds_bucket: le is never 0.35"),
            ('sum(rate(eshop_imports_total{outcome="failed"}[5m])) / sum(rate(eshop_imports_all[5m]))', "unknown metric eshop_imports_all"),
        ):
            self.assertIn(expected, contract.problems(query, METRICS), query)

    def test_prometheus_can_read_every_dashboard_query(self) -> None:
        queries = [t["expr"].replace("$__range", "1h").replace("$__rate_interval", "1m") for _, p in panels() for t in p["targets"]]
        rules_file = {"groups": [{"name": "g", "rules": [{"record": f"q:{n}", "expr": q} for n, q in enumerate(queries)]}]}
        with tempfile.TemporaryDirectory(dir=support.REPO / "tests" / "monitoring") as folder:
            Path(folder).chmod(0o755)
            for name, content, code in (("good", rules_file, 0), ("bad", {"groups": [{"name": "g", "rules": [{"record": "x", "expr": "sum("}]}]}, 1)):
                (Path(folder) / f"{name}.yml").write_text(json.dumps(content), encoding="utf-8")
                run = support.tool("PROMETHEUS_IMAGE", "promtool", "check", "rules", f"{name}.yml", folder=Path(folder))
                self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                self.assertEqual(f"{len(queries)} rules found" in run.stdout, code == 0)


class DashboardTests(unittest.TestCase):
    def test_the_seven_dashboards(self) -> None:
        found = dashboards()
        self.assertEqual([d["title"] for d in found], TITLES)
        listed = re.findall(r"grafana/dashboards/([\w-]+)\.json", (manifests.FOLDER / "kustomization.yaml").read_text(encoding="utf-8"))
        self.assertEqual(sorted(f"eshop-{name}" for name in listed), sorted(d["uid"] for d in found))
        for dashboard in found:
            self.assertLessEqual(len(dashboard["panels"]), 10, dashboard["title"])
            self.assertFalse(dashboard["editable"])

    def test_every_panel_explains_itself(self) -> None:
        for title, panel in panels():
            with self.subTest(dashboard=title, panel=panel["title"]):
                defaults = panel["fieldConfig"]["defaults"]
                self.assertTrue(20 <= len(panel["description"]) <= 160 and panel["description"].endswith("."), panel["description"])
                self.assertTrue(defaults["unit"] and defaults["noValue"] and defaults["thresholds"]["steps"])
                self.assertEqual(panel["datasource"]["uid"], "prometheus")
                self.assertIn(panel["type"], {"stat", "timeseries", "bargauge", "table", "state-timeline"})  # all built in

    def test_panels_do_not_overlap(self) -> None:
        for dashboard in dashboards():
            taken: set[tuple[int, int]] = set()
            for panel in dashboard["panels"]:
                place = panel["gridPos"]
                cells = {(x, y) for x in range(place["x"], place["x"] + place["w"]) for y in range(place["y"], place["y"] + place["h"])}
                self.assertTrue(cells.isdisjoint(taken) and place["x"] + place["w"] <= 24, (dashboard["title"], panel["title"]))
                taken |= cells


if __name__ == "__main__":
    unittest.main()
