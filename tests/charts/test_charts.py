"""The rendered charts fulfil ADR-0027 and fit to the files around them (SHOP-086). Needs Helm."""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network, probes, render, rules, services
from cluster_secrets import HOLDERS, NAMESPACE, ROLES

DATA, APP = render.local("eshop-data"), render.local("eshop-app")
PODS = rules.workloads(DATA + APP)


def setUpModule() -> None:
    render.require_complete(rules.missing_workloads(DATA + APP))


def named(documents: list[render.Document], kind: str, name: str) -> render.Document:
    return next(d for d in documents if (d["kind"], d["metadata"]["name"]) == (kind, name))


def container(name: str) -> dict:
    return PODS[name]["spec"]["template"]["spec"]["containers"][0]


def settings(name: str, pods: dict[str, render.Document] = PODS) -> dict[str, str]:
    """The settings of a workload that are not secret."""
    return {e["name"]: e["value"] for e in pods[name]["spec"]["template"]["spec"]["containers"][0]["env"]}


# Not settings of the application: switches of the libraries that the assistant uses.
LIBRARY_SWITCHES = {"LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"}


def declared_settings() -> set[str]:
    """The names the backend reads: the fields of its Settings classes. Parsed, because this test runs without
    the packages of the backend."""
    names: set[str] = set()
    for path in sorted((render.REPO / "backend" / "app" / "core").glob("settings*.py")):
        classes = [node for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(node, ast.ClassDef)
                   and node.name.endswith("Settings")]  # fmt: skip
        fields = [item.target for node in classes for item in node.body if isinstance(item, ast.AnnAssign)]
        names |= {field.id.upper() for field in fields if isinstance(field, ast.Name)}
    return names


class RenderedCharts(unittest.TestCase):
    def test_every_object_fulfils_the_rules(self) -> None:
        self.assertEqual(set(PODS), set(rules.USERS))
        self.assertEqual(rules.problems(DATA, APP), [])

    def test_open_connections_are_exactly_those_of_the_adr(self) -> None:
        self.assertEqual(network.differences(DATA + APP), [])

    def test_the_services_are_exactly_the_approved_ones(self) -> None:
        self.assertEqual(services.differences(DATA + APP), [])

    def test_each_chart_closes_the_namespace(self) -> None:
        for chart in (DATA, APP):
            deny = [d["spec"] for d in chart if d["metadata"]["name"].endswith("-default-deny")]
            self.assertEqual(deny, [{"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}])

    def test_the_migration_finds_everything_before_its_own_chart_exists(self) -> None:
        names = {d["metadata"]["name"] for d in DATA}
        self.assertLessEqual({"migrate-to-postgres-out", "migrate-to-postgres-in", "all-to-dns"}, names)
        sources = container("migrate")["envFrom"]
        self.assertEqual(sources, [{"secretRef": {"name": "migrate-secrets"}}])  # no ConfigMap of the chart

    def test_the_migration_has_time_and_allows_a_rollback(self) -> None:
        job = PODS["migrate"]["spec"]
        attempt = 60 + 120  # longest waits for PostgreSQL and for another migration (migration_guard.py)
        self.assertGreaterEqual(job["activeDeadlineSeconds"], (job["backoffLimit"] + 1) * attempt + 120)
        self.assertEqual(settings("migrate")["MIGRATION_ALLOW_NEWER_DATABASE"], "true")

    def test_an_outage_of_the_database_does_not_restart_the_worker(self) -> None:
        worker = container("worker")
        for probe in ("startupProbe", "livenessProbe"):
            self.assertEqual(worker[probe]["exec"]["command"], ["python", "-m", "app.worker_health", "--live"])
        self.assertEqual(worker["readinessProbe"]["exec"]["command"], ["python", "-m", "app.worker_health"])

    def test_the_backend_needs_the_database_only_to_start(self) -> None:
        backend = container("backend")
        paths = [backend[probe]["httpGet"]["path"] for probe in ("startupProbe", "readinessProbe", "livenessProbe")]
        self.assertEqual(paths, ["/health/ready", "/health/live", "/health/live"])
        start = backend["startupProbe"]  # an outage during the start must not become a chain of restarts
        self.assertGreaterEqual(start["periodSeconds"] * start["failureThreshold"], 600)

    def test_the_frontend_waits_as_long_as_the_backend_may_take(self) -> None:
        waits = {name: container(name)["startupProbe"] for name in ("frontend", "backend")}
        seconds = {name: probe["periodSeconds"] * probe["failureThreshold"] for name, probe in waits.items()}
        self.assertGreaterEqual(seconds["frontend"], seconds["backend"])

    def test_the_root_helper_of_the_postgres_image_cannot_run(self) -> None:
        self.assertEqual(named(DATA, "ConfigMap", "postgres-no-gosu")["data"], {"gosu": ""})
        self.assertIn({"name": "no-gosu", "mountPath": "/usr/local/bin/gosu", "subPath": "gosu", "readOnly": True},
                      container("postgres")["volumeMounts"])  # fmt: skip
        volumes = PODS["postgres"]["spec"]["template"]["spec"]["volumes"]
        self.assertIn({"name": "no-gosu", "configMap": {"name": "postgres-no-gosu", "defaultMode": 0o444}}, volumes)

    def test_connection_budget(self) -> None:
        self.assertEqual(rules.connections(APP), 35)  # 2 x (10 + 1 for readiness), 10, 2 for the Watchdog, 1

    def test_settings_belong_to_the_version_of_the_pod(self) -> None:
        """In the pod template, not in a ConfigMap: after a failed update a restarted old pod keeps its own."""
        self.assertEqual([d["metadata"]["name"] for d in APP if d["kind"] == "ConfigMap"], [])
        run = render.template("eshop-app", *render.LOCAL["eshop-app"], "--set", "features.assistant=false")
        other = rules.workloads(render.parse(run.stdout))
        for name, changed in (("backend", True), ("worker", False), ("watchdog", False)):
            self.assertEqual(PODS[name]["spec"]["template"] != other[name]["spec"]["template"], changed, name)

    def test_metrics_are_on_and_tracing_is_off(self) -> None:
        for name in ("backend", "worker"):
            found = settings(name)
            self.assertEqual((found["METRICS_ENABLED"], found["METRICS_HOST"], found["TRACING_ENABLED"]), ("true", "0.0.0.0", "false"))
            self.assertNotIn("TRACING_OTLP_ENDPOINT", found)
        for name, workload, key in (("backend-metrics", "backend", "METRICS_PORT"), ("worker-metrics", "worker", "WORKER_METRICS_PORT"),
                                    ("watchdog-metrics", "watchdog", "WATCHDOG_PORT")):  # fmt: skip
            service = named(APP, "Service", name)["spec"]
            port = int(settings(workload)[key])
            self.assertEqual([(p["port"], p["targetPort"]) for p in service["ports"]], [(port, port)])
            self.assertEqual(service["selector"]["app.kubernetes.io/component"], workload)
            self.assertIn(port, [p["containerPort"] for p in container(workload)["ports"]])
            self.assertIn(("prometheus", workload, port), network.FROM_MONITORING)
        self.assertEqual([p["port"] for p in named(APP, "Service", "backend")["spec"]["ports"]], [8000])  # not on the public one

    def test_all_processes_agree_about_the_schedules(self) -> None:
        """The worker runs them; the API and the Watchdog report a schedule that is late."""
        found = [{key: value for key, value in settings(name).items() if key.startswith("SCHEDULE_")}
                 for name in ("worker", "backend", "watchdog")]  # fmt: skip
        self.assertEqual(found[0], found[1])
        self.assertEqual(found[0], found[2])
        self.assertEqual(set(found[0]), {name for name in declared_settings() if name.startswith("SCHEDULE_")})

    def test_the_watchdog_has_accounts_of_its_own(self) -> None:
        found = settings("watchdog")
        self.assertTrue({found["WATCHDOG_POSTGRES_USER"], found["WATCHDOG_REDIS_USER"]}.isdisjoint(
            {found["POSTGRES_USER"], found["REDIS_USER"], ROLES["migration role"], ROLES["superuser"]}))  # fmt: skip
        self.assertEqual(found["WATCHDOG_POSTGRES_USER"], ROLES["watchdog role"])
        self.assertEqual(set(HOLDERS["watchdog-secrets"]), {"WATCHDOG_POSTGRES_PASSWORD", "WATCHDOG_REDIS_PASSWORD"})

    def test_the_watchdog_asks_the_metrics_port_of_the_api(self) -> None:
        """Only the frontend may call port 8000: the backend trusts the address that its callers forward (risk K3)."""
        port = settings("backend")["METRICS_PORT"]
        self.assertEqual(settings("watchdog")["WATCHDOG_API_URL"], f"http://backend-metrics:{port}")
        self.assertIn(("watchdog", "backend", int(port)), network.CONNECTIONS)
        self.assertEqual([source for source, target, port in network.CONNECTIONS if (target, port) == ("backend", 8000)], ["frontend"])

    def test_nothing_switches_on_another_exporter(self) -> None:
        """With tracing on, the application refuses to start when any OTEL_* setting exists."""
        run = render.template("eshop-app", *render.LOCAL["eshop-app"], "--set", "tracing.enabled=true")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("OTEL_", run.stdout)

    def test_time_to_stop_covers_the_work(self) -> None:
        for name, delay in (("backend", probes.DRAIN_SECONDS), ("worker", 0)):
            grace = PODS[name]["spec"]["template"]["spec"]["terminationGracePeriodSeconds"]
            self.assertGreaterEqual(grace, int(settings(name)["SHUTDOWN_TIMEOUT_SECONDS"]) + delay + 3 + 5, name)
            self.assertGreaterEqual(grace, 40, name)  # measured in Batch A

        frontend = PODS["frontend"]["spec"]["template"]["spec"]["terminationGracePeriodSeconds"]
        self.assertGreaterEqual(frontend, probes.DRAIN_SECONDS + 20)  # as long as the backend works on an open request

    def test_both_servers_can_mark_that_they_stop(self) -> None:
        """The root file system is read-only, so the file needs the volume at /tmp. Both read this path by default."""
        for name in ("backend", "frontend"):
            self.assertIn("touch /tmp/draining ", container(name)["lifecycle"]["preStop"]["exec"]["command"][-1])
            self.assertIn({"name": "tmp", "mountPath": "/tmp"}, container(name)["volumeMounts"])
            self.assertNotIn("DRAIN_FILE", settings(name))

    def test_nothing_local_is_built_into_the_templates(self) -> None:
        run = render.template("eshop-app", *render.CLOUD)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotRegex(run.stdout, r"eshop-local|127\.0\.0\.1|10\.244|30080|nodePort")
        backend = settings("backend", rules.workloads(render.parse(run.stdout)))
        self.assertEqual((backend["SESSION_COOKIE_SECURE"], backend["ADMIN_MFA_REQUIRED"]), ("true", "true"))


class SurroundingFiles(unittest.TestCase):
    """The same fact in two places must be the same."""

    def test_local_values_match_the_cluster(self) -> None:
        kind = (render.K8S / "kind-cluster.yaml").read_text(encoding="utf-8")
        pod_range = re.search(r"podSubnet: (\S+)", kind)[1]
        self.assertEqual(settings("backend")["FORWARDED_ALLOW_IPS"], pod_range)
        self.assertEqual(network.POD_RANGE, pod_range)
        rule = named(APP, "NetworkPolicy", "outside-to-frontend-in")["spec"]["ingress"][0]["from"][0]["ipBlock"]
        self.assertEqual(rule["except"], [pod_range])
        port = named(APP, "Service", "frontend")["spec"]["ports"][0]["nodePort"]
        self.assertIn(f"containerPort: {port}\n", kind)

    def test_images_are_the_pinned_ones(self) -> None:
        for name in ("postgres", "redis", "mailpit"):
            image = render.pins()[f"{name.upper()}_IMAGE"].split("@")[0]
            self.assertEqual(container(name)["image"], f"eshop-local/{image}")

    def test_the_frontend_has_the_memory_limit_of_compose(self) -> None:
        compose = (render.REPO / "compose.yaml").read_text(encoding="utf-8")
        found = re.findall(r"limits: \{memory: (\d+)M\}", compose)
        self.assertEqual(found, ["768"])  # the only limit there; measured, docs/SECURITY.md section 9
        self.assertEqual(container("frontend")["resources"]["limits"]["memory"], f"{found[0]}Mi")

    def test_init_scripts_are_those_of_compose(self) -> None:
        docker = render.REPO / "deployment" / "docker"
        files = {path.name: path for path in docker.glob("postgres/*/*") if path.suffix in (".sql", ".sh")}
        init = named(DATA, "ConfigMap", "postgres-init")["data"]
        self.assertEqual(init.keys(), files.keys())
        for name, path in [*files.items(), ("start-redis.sh", docker / "redis" / "start-redis.sh")]:
            text = init.get(name) or named(DATA, "ConfigMap", "redis-start")["data"][name]
            self.assertEqual(text.strip(), path.read_text(encoding="utf-8").strip(), name)

    def test_secrets_are_the_ones_the_script_creates(self) -> None:
        used = {s["secretRef"]["name"] for name in PODS for s in container(name).get("envFrom", []) if "secretRef" in s}
        self.assertEqual(used, set(HOLDERS))
        self.assertIn(f"  name: {NAMESPACE}\n", (render.K8S / "namespace.yaml").read_text(encoding="utf-8"))
        server = settings("postgres")
        self.assertEqual(ROLES, {"superuser": server["POSTGRES_USER"], "application role": server["POSTGRES_APP_USER"],
                                 "migration role": server["POSTGRES_MIGRATION_USER"],
                                 "watchdog role": settings("watchdog")["WATCHDOG_POSTGRES_USER"]})  # fmt: skip

    def test_every_setting_exists_in_the_application(self) -> None:
        """A misspelled name would be ignored by the application without a word."""
        used = {key for name in ("backend", "worker", "migrate", "watchdog")
                for key in {*settings(name), *HOLDERS[f"{name}-secrets"]}}  # fmt: skip
        self.assertEqual(used - declared_settings() - LIBRARY_SWITCHES, set())
        code = [path for folder in ("src", "server") for path in (render.REPO / "frontend" / folder).rglob("*.*s")]
        source = "".join(path.read_text(encoding="utf-8") for path in code if ".test." not in path.name)
        self.assertEqual({key for key in settings("frontend") if not re.search(rf"\b{key}\b", source)}, set())

    def test_roles_are_the_same_on_both_sides(self) -> None:
        config, server, migrate = settings("backend"), settings("postgres"), settings("migrate")
        self.assertEqual(server["POSTGRES_APP_USER"], config["POSTGRES_USER"])
        self.assertEqual({server["POSTGRES_APP_DB"]}, {config["POSTGRES_DB"], migrate["POSTGRES_DB"]})
        self.assertEqual(server["POSTGRES_MIGRATION_USER"], migrate["POSTGRES_MIGRATION_USER"])
        self.assertEqual({"name": "REDIS_USER", "value": config["REDIS_USER"]}, container("redis")["env"][0])


if __name__ == "__main__":
    unittest.main()
