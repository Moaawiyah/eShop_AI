"""The rendered charts fulfil ADR-0027 and fit to the files around them (SHOP-086). Needs Helm."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import network, render, rules
from cluster_secrets import HOLDERS, NAMESPACE, ROLES

DATA, APP = render.local("eshop-data"), render.local("eshop-app")
PODS = rules.workloads(DATA + APP)


def named(documents: list[render.Document], kind: str, name: str) -> render.Document:
    return next(d for d in documents if (d["kind"], d["metadata"]["name"]) == (kind, name))


def container(name: str) -> dict:
    return PODS[name]["spec"]["template"]["spec"]["containers"][0]


class RenderedCharts(unittest.TestCase):
    def test_every_object_fulfils_the_rules(self) -> None:
        self.assertEqual(set(PODS), set(rules.USERS))
        self.assertEqual(rules.problems(DATA, APP), [])

    def test_open_connections_are_exactly_those_of_the_adr(self) -> None:
        self.assertEqual(network.differences(DATA + APP), [])

    def test_the_application_alone_is_closed(self) -> None:
        """Without `eshop-data` there is no rule to any data service, and nothing else opens instead."""
        self.assertEqual({end for _, end, _ in network.allowed(APP)}, {"frontend", "backend"})
        for chart in (DATA, APP):
            deny = [d["spec"] for d in chart if d["metadata"]["name"].endswith("-default-deny")]
            self.assertEqual(deny, [{"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}])

    def test_the_migration_finds_its_network_rules_before_its_own_chart_exists(self) -> None:
        self.assertIn(("migrate", "postgres", 5432), network.allowed(DATA))
        sources = container("migrate")["envFrom"]
        self.assertEqual(sources, [{"secretRef": {"name": "migrate-secrets"}}])  # no ConfigMap of the chart

    def test_the_root_helper_of_the_postgres_image_cannot_run(self) -> None:
        self.assertEqual(named(DATA, "ConfigMap", "postgres-no-gosu")["data"], {"gosu": ""})
        self.assertIn({"name": "no-gosu", "mountPath": "/usr/local/bin/gosu", "subPath": "gosu", "readOnly": True},
                      container("postgres")["volumeMounts"])  # fmt: skip
        volumes = PODS["postgres"]["spec"]["template"]["spec"]["volumes"]
        self.assertIn({"name": "no-gosu", "configMap": {"name": "postgres-no-gosu", "defaultMode": 0o444}}, volumes)

    def test_connection_budget(self) -> None:
        self.assertEqual(rules.connections(APP), 31)

    def test_pods_are_replaced_when_their_settings_change(self) -> None:
        run = render.template("eshop-app", *render.LOCAL["eshop-app"], "--set", "features.assistant=false")
        other = rules.workloads(render.parse(run.stdout))
        for name, changed in (("backend", True), ("worker", False)):
            before, after = (w[name]["spec"]["template"]["metadata"]["annotations"] for w in (PODS, other))
            self.assertEqual(before != after, changed, name)

    def test_time_to_stop_covers_the_work(self) -> None:
        config = named(APP, "ConfigMap", "app-config")["data"]
        for name, delay in (("backend", 5), ("worker", 0)):
            grace = PODS[name]["spec"]["template"]["spec"]["terminationGracePeriodSeconds"]
            self.assertGreaterEqual(grace, int(config["SHUTDOWN_TIMEOUT_SECONDS"]) + delay + 3 + 5, name)

    def test_nothing_local_is_built_into_the_templates(self) -> None:
        run = render.template("eshop-app", *render.CLOUD)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotRegex(run.stdout, r"eshop-local|127\.0\.0\.1|10\.244|30080|nodePort")
        backend = named(render.parse(run.stdout), "ConfigMap", "backend-config")["data"]
        self.assertEqual((backend["SESSION_COOKIE_SECURE"], backend["ADMIN_MFA_REQUIRED"]), ("true", "true"))


class SurroundingFiles(unittest.TestCase):
    """The same fact in two places must be the same."""

    def test_local_values_match_the_cluster(self) -> None:
        kind = (render.K8S / "kind-cluster.yaml").read_text(encoding="utf-8")
        pod_range = re.search(r"podSubnet: (\S+)", kind)[1]
        self.assertEqual(named(APP, "ConfigMap", "backend-config")["data"]["FORWARDED_ALLOW_IPS"], pod_range)
        rule = named(APP, "NetworkPolicy", "outside-to-frontend-in")["spec"]["ingress"][0]["from"][0]["ipBlock"]
        self.assertEqual(rule["except"], [pod_range])
        port = named(APP, "Service", "frontend")["spec"]["ports"][0]["nodePort"]
        self.assertIn(f"containerPort: {port}\n", kind)

    def test_images_are_the_pinned_ones(self) -> None:
        for name in ("postgres", "redis", "mailpit"):
            image = render.pins()[f"{name.upper()}_IMAGE"].split("@")[0]
            self.assertEqual(container(name)["image"], f"eshop-local/{image}")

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
        server = {e["name"]: e["value"] for e in container("postgres")["env"]}
        self.assertEqual(ROLES, {"superuser": server["POSTGRES_USER"], "application role": server["POSTGRES_APP_USER"],
                                 "migration role": server["POSTGRES_MIGRATION_USER"]})  # fmt: skip

    def test_every_setting_exists_in_the_application(self) -> None:
        """A misspelled name would be ignored by the application without a word."""
        text = (render.REPO / ".env.example").read_text(encoding="utf-8")
        known = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", text, re.M)) | {"LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"}
        used = {key for d in APP if d["kind"] == "ConfigMap" for key in d["data"]}
        used |= {e["name"] for name in ("migrate", "frontend") for e in container(name)["env"]}
        used |= {key for name in ("backend", "worker", "migrate") for key in HOLDERS[f"{name}-secrets"]}
        self.assertEqual(used - known, set())

    def test_roles_are_the_same_on_both_sides(self) -> None:
        config = named(APP, "ConfigMap", "app-config")["data"]
        server = {e["name"]: e["value"] for e in container("postgres")["env"]}
        migrate = {e["name"]: e["value"] for e in container("migrate")["env"]}
        self.assertEqual(server["POSTGRES_APP_USER"], config["POSTGRES_USER"])
        self.assertEqual({server["POSTGRES_APP_DB"]}, {config["POSTGRES_DB"], migrate["POSTGRES_DB"]})
        self.assertEqual(server["POSTGRES_MIGRATION_USER"], migrate["POSTGRES_MIGRATION_USER"])
        self.assertEqual({"name": "REDIS_USER", "value": config["REDIS_USER"]}, container("redis")["env"][0])


if __name__ == "__main__":
    unittest.main()
