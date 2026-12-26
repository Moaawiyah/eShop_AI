"""Secrets of the local cluster (SHOP-092): who gets what, nothing visible, nothing changed without need.

No cluster: `kubectl` is a stub that keeps the Secrets in a file and logs its arguments and its input.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from cluster_secrets import HOLDERS

STUB = f"""#!{sys.executable}
import base64, json, os, sys
from pathlib import Path
home, args = Path(os.environ["STUB_HOME"]), sys.argv[3:]
state = home / "secrets.json"
stored = json.loads(state.read_text())
text = "" if args[0] == "get" else (sys.stdin.read() if "-f" in args or "-i" in args else "")
with (home / "calls.log").open("a") as log:
    log.write(json.dumps([sys.argv[1:], text]) + "\\n")
if args[0] == os.environ.get("STUB_FAIL"):
    sys.exit("cannot use this: " + text)
if args[:2] == ["get", "secrets"]:
    print(json.dumps({{"items": list(stored.values())}}))
elif args[0] == "get" and args[2] in os.environ.get("STUB_OBJECTS", "").split():
    print(args[2])
elif args[0] in ("create", "replace"):
    item = json.loads(text)
    name = item["metadata"]["name"]
    if (name in stored) != (args[0] == "replace"):
        sys.exit("wrong verb for " + name)
    item["metadata"]["resourceVersion"] = "2"
    item["data"] = {{k: base64.b64encode(v.encode()).decode() for k, v in item.pop("stringData").items()}}
    stored[name] = item
    state.write_text(json.dumps(stored))
"""


class ClusterSecretsTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        stub = self.home / "kubectl"
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o755)
        self.write({})

    def write(self, stored: dict) -> None:
        (self.home / "secrets.json").write_text(json.dumps(stored), encoding="utf-8")

    def stored(self) -> dict[str, dict[str, str]]:
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        return {name: {k: base64.b64decode(v).decode() for k, v in item["data"].items()} for name, item in items.items()}

    def lose(self, name: str) -> None:
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        del items[name]
        self.write(items)

    def run_script(self, *args: str, **env: str) -> tuple[int, str, list[tuple[list[str], str]]]:
        """Exit code, output and kubectl calls; checks every time that no value was visible."""
        log = self.home / "calls.log"
        log.write_text("", encoding="utf-8")
        before = self.stored()
        run = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "cluster_secrets.py"), "--context", "kind-eshop", *args],
            capture_output=True, text=True, check=False,
            env={"PATH": f"{self.home}:{os.environ['PATH']}", "STUB_HOME": str(self.home)} | env,
        )  # fmt: skip
        calls = [tuple(json.loads(line)) for line in log.read_text(encoding="utf-8").splitlines()]
        sent = {value for _, text in calls for value in re.findall(r"[\w=,-]{44,}", text)}
        visible = run.stdout + run.stderr + json.dumps([arguments for arguments, _ in calls])
        for value in sent | {v for state in (before, self.stored()) for data in state.values() for v in data.values()}:
            self.assertNotIn(value, visible)
            self.assertNotIn(base64.b64encode(value.encode()).decode(), visible)
        return run.returncode, run.stdout + run.stderr, calls

    def verbs(self, calls: list[tuple[list[str], str]]) -> list[str]:
        return [arguments[2] for arguments, _ in calls if arguments[2] != "get"]

    def test_first_run_gives_each_workload_only_what_it_needs(self) -> None:
        code, output, calls = self.run_script()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.verbs(calls), ["create"] * 5)
        found = self.stored()
        self.assertEqual({name: set(data) for name, data in found.items()}, {
            "postgres-secrets": {"POSTGRES_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_MIGRATION_PASSWORD"},
            "redis-secrets": {"REDIS_PASSWORD"},
            "migrate-secrets": {"POSTGRES_MIGRATION_PASSWORD"},
            "worker-secrets": {"POSTGRES_PASSWORD", "REDIS_PASSWORD", "LOG_PSEUDONYM_KEY", "NOTIFICATION_ENCRYPTION_KEY"},
            "backend-secrets": {"POSTGRES_PASSWORD", "REDIS_PASSWORD", "LOG_PSEUDONYM_KEY", "NOTIFICATION_ENCRYPTION_KEY",
                                "MFA_ENCRYPTION_KEY", "AI_KEY_SALT"}})  # fmt: skip
        migration = found["migrate-secrets"]["POSTGRES_MIGRATION_PASSWORD"]
        superuser = found["postgres-secrets"]["POSTGRES_PASSWORD"]
        for name in ("backend-secrets", "worker-secrets"):
            self.assertEqual(found[name]["POSTGRES_PASSWORD"], found["postgres-secrets"]["POSTGRES_APP_PASSWORD"])
            self.assertEqual(found[name]["REDIS_PASSWORD"], found["redis-secrets"]["REDIS_PASSWORD"])
            self.assertTrue({migration, superuser}.isdisjoint(found[name].values()))
        self.assertEqual(migration, found["postgres-secrets"]["POSTGRES_MIGRATION_PASSWORD"])
        distinct = {value for data in found.values() for value in data.values()}
        self.assertEqual(len(distinct), len({name for keys in HOLDERS.values() for name in keys.values()}))
        self.assertGreaterEqual(min(map(len, distinct)), 44)

    def test_a_second_run_changes_nothing(self) -> None:
        self.run_script()
        before = self.stored()
        code, output, calls = self.run_script(STUB_OBJECTS="data-postgres-0")
        self.assertEqual((code, self.verbs(calls), self.stored()), (0, [], before), output)
        self.assertEqual(output.count("unchanged"), 5)

    def test_a_lost_secret_gets_the_shared_values_back(self) -> None:
        self.run_script()
        before = self.stored()
        self.lose("backend-secrets")
        self.run_script(STUB_OBJECTS="data-postgres-0")
        after = self.stored()
        for key in ("POSTGRES_PASSWORD", "REDIS_PASSWORD", "LOG_PSEUDONYM_KEY", "NOTIFICATION_ENCRYPTION_KEY"):
            self.assertEqual(after["backend-secrets"][key], before["backend-secrets"][key], key)
        self.assertNotEqual(after["backend-secrets"]["AI_KEY_SALT"], before["backend-secrets"]["AI_KEY_SALT"])

    def test_it_refuses_when_the_database_would_be_locked_out_or_secrets_disagree(self) -> None:
        self.run_script()
        self.lose("postgres-secrets")
        code, output, calls = self.run_script(STUB_OBJECTS="data-postgres-0")
        self.assertEqual((code, self.verbs(calls)), (1, []))
        self.assertIn("--rotate postgres", output)
        self.assertEqual(self.run_script()[0], 0)  # without a database there is nothing to lose
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        items["redis-secrets"]["data"]["REDIS_PASSWORD"] = base64.b64encode(b"another value").decode()
        self.write(items)
        code, output, calls = self.run_script()
        self.assertEqual((code, self.verbs(calls)), (1, []))
        self.assertIn("--rotate redis", output)
        self.assertEqual(self.run_script("--rotate", "redis")[0], 0)  # which repairs it
        self.assertEqual(self.stored()["redis-secrets"], {"REDIS_PASSWORD": self.stored()["worker-secrets"]["REDIS_PASSWORD"]})

    def changed(self, group: str, **env: str) -> tuple[set[str], dict, dict, list[tuple[list[str], str]]]:
        self.run_script()
        before = self.stored()
        code, output, calls = self.run_script("--rotate", group, **env)
        self.assertEqual(code, 0, output)
        after = self.stored()
        return {f"{n}/{k}" for n in after for k in after[n] if after[n][k] != before[n][k]}, before, after, calls

    def test_rotating_the_database_passwords(self) -> None:
        objects = "data-postgres-0 backend worker redis"
        changed, _, after, calls = self.changed("postgres", STUB_OBJECTS=objects)
        self.assertEqual(changed, {"postgres-secrets/POSTGRES_PASSWORD", "postgres-secrets/POSTGRES_APP_PASSWORD",
                                   "postgres-secrets/POSTGRES_MIGRATION_PASSWORD", "backend-secrets/POSTGRES_PASSWORD",
                                   "migrate-secrets/POSTGRES_MIGRATION_PASSWORD", "worker-secrets/POSTGRES_PASSWORD"})  # fmt: skip
        self.assertEqual(self.verbs(calls)[0], "exec")  # the database first: repeating repairs a broken-off run
        sql = next(text for arguments, text in calls if arguments[2] == "exec").splitlines()
        self.assertIn("log_min_error_statement = 'panic'", sql[0])
        self.assertIn(f"ALTER ROLE eshop_migrator PASSWORD '{after['migrate-secrets']['POSTGRES_MIGRATION_PASSWORD']}';", sql)
        self.assertEqual(len(sql), 4)
        restarted = [arguments[4] for arguments, _ in calls if arguments[2:4] == ["rollout", "restart"]]
        self.assertEqual(restarted, ["deployment/backend", "deployment/worker"])

    def test_rotating_redis_restarts_the_server_first(self) -> None:
        changed, _, _, calls = self.changed("redis", STUB_OBJECTS="backend worker redis")
        self.assertEqual(changed, {f"{n}-secrets/REDIS_PASSWORD" for n in ("redis", "backend", "worker")})
        restarted = [arguments[4] for arguments, _ in calls if arguments[2:4] == ["rollout", "restart"]]
        self.assertEqual(restarted, ["deployment/redis", "deployment/backend", "deployment/worker"])

    def test_rotating_keys_keeps_the_old_sealing_keys(self) -> None:
        changed, before, after, _ = self.changed("keys")
        self.assertEqual({item.split("/")[1] for item in changed},
                         {"LOG_PSEUDONYM_KEY", "AI_KEY_SALT", "MFA_ENCRYPTION_KEY", "NOTIFICATION_ENCRYPTION_KEY"})  # fmt: skip
        for key in ("MFA_ENCRYPTION_KEY", "NOTIFICATION_ENCRYPTION_KEY"):
            new, old = after["backend-secrets"][key].split(",")
            self.assertEqual(old, before["backend-secrets"][key])
            self.assertNotEqual(new, old)
        self.assertNotIn(before["backend-secrets"]["AI_KEY_SALT"], after["backend-secrets"]["AI_KEY_SALT"])

    def test_a_failing_kubectl_shows_no_value(self) -> None:
        for verb, args in (("create", ()), ("exec", ("--rotate", "postgres"))):
            code, output, calls = self.run_script(*args, STUB_FAIL=verb, STUB_OBJECTS="" if not args else "data-postgres-0")
            self.assertEqual((code, "(hidden)" in output, self.stored()), (1, True, {}), verb)
            self.assertTrue(any(text for _, text in calls))

    def test_other_clusters_are_refused(self) -> None:
        for context in ("docker-desktop", "kind-other", "arn:aws:eks:eu-west-1:1:cluster/eshop"):
            code, _, calls = self.run_script("--context", context)
            self.assertEqual((code, calls), (2, []), context)


if __name__ == "__main__":
    unittest.main()
