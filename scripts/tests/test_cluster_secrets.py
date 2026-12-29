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
import watchdog_account
from cluster_secrets import HOLDERS

STUB = f"""#!{sys.executable}
import base64, json, os, sys
from pathlib import Path
home, args = Path(os.environ["STUB_HOME"]), sys.argv[3:]
state, marks = home / "secrets.json", home / "marks.json"
marked = json.loads(marks.read_text()) if marks.exists() else {{}}
stored = json.loads(state.read_text())
text = "" if args[0] == "get" else (sys.stdin.read() if "-f" in args or "-i" in args else "")
with (home / "calls.log").open("a") as log:
    log.write(json.dumps([sys.argv[1:], text]) + "\\n")
if " ".join(args).startswith(os.environ.get("STUB_FAIL") or "-"):
    sys.exit("cannot use this: " + text + "." * int(os.environ.get("STUB_PADDING", "0")))
if args[:2] == ["get", "secrets"]:
    print(json.dumps({{"items": list(stored.values())}}))
elif args[:2] == ["get", "configmaps"]:
    print(json.dumps({{"items": list(marked.values())}}))
elif args[0] == "delete":
    del marked[args[2]]
    marks.write_text(json.dumps(marked))
elif args[0] == "create" and json.loads(text)["kind"] == "ConfigMap":
    item = json.loads(text)
    if item["metadata"]["name"] in marked:
        sys.exit("already there")
    marked[item["metadata"]["name"]] = item
    marks.write_text(json.dumps(marked))
elif args[0] == "exec" and "refobjid" in text:
    print(os.environ.get("STUB_EXTRA", ""), end="")
elif args[0] == "exec" and "GRANT CONNECT ON DATABASE" in text:
    print(os.environ.get("STUB_OPEN", ""), end="")
elif args[0] == "get" and args[-1].startswith("jsonpath="):
    print("True" if args[2] in os.environ.get("STUB_READY", "").split() else "")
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

    def changes(self, calls: list[tuple[list[str], str]]) -> list[tuple[list[str], str]]:
        """Everything but reading and the marks of a rotation, which have their own test."""
        return [(a, text) for a, text in calls if a[2] not in ("get", "delete") and '"ConfigMap"' not in text]

    def verbs(self, calls: list[tuple[list[str], str]]) -> list[str]:
        return [arguments[2] for arguments, _ in self.changes(calls)]

    def test_first_run_gives_each_workload_only_what_it_needs(self) -> None:
        code, output, calls = self.run_script()
        self.assertEqual(code, 0, output)
        self.assertEqual(self.verbs(calls), ["create"] * 6)
        found = self.stored()
        self.assertEqual({name: set(data) for name, data in found.items()}, {
            "postgres-secrets": {"POSTGRES_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_MIGRATION_PASSWORD",
                                 "WATCHDOG_POSTGRES_PASSWORD"},
            "redis-secrets": {"REDIS_PASSWORD", "WATCHDOG_REDIS_PASSWORD"},
            "watchdog-secrets": {"WATCHDOG_POSTGRES_PASSWORD", "WATCHDOG_REDIS_PASSWORD"},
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
        self.assertEqual(output.count("unchanged"), 6)

    def test_a_lost_secret_gets_the_shared_values_back(self) -> None:
        self.run_script()
        before = self.stored()
        for name in ("worker-secrets", "redis-secrets", "migrate-secrets", "postgres-secrets"):
            self.lose(name)
            code, output, _ = self.run_script(STUB_OBJECTS="data-postgres-0" if name != "postgres-secrets" else "")
            self.assertEqual(code, 0, output)
        after = self.stored()
        superuser = after["postgres-secrets"].pop("POSTGRES_PASSWORD")  # only that Secret holds it
        self.assertNotEqual(superuser, before["postgres-secrets"].pop("POSTGRES_PASSWORD"))
        self.assertEqual(after, before)

    def test_a_lost_mfa_key_is_never_replaced_silently(self) -> None:
        """A new key could not open the MFA secrets in the database: all staff would be locked out."""
        self.run_script()
        self.lose("backend-secrets")
        for arguments in ((), ("--rotate", "postgres"), ("--rotate", "redis")):
            code, output, calls = self.run_script(*arguments, STUB_OBJECTS="data-postgres-0")
            self.assertEqual((code, self.verbs(calls)), (1, []), output)
            self.assertIn("mfa sealing", output)
            self.assertIn("--rotate keys", output)
        self.assertEqual(self.run_script("--rotate", "keys", STUB_OBJECTS="data-postgres-0")[0], 0)

    def test_everything_lost_needs_one_clear_decision(self) -> None:
        for group, expected in ((None, 1), ("postgres", 1), ("keys", 1), ("all", 0)):
            arguments = ("--rotate", group) if group else ()
            code, output, calls = self.run_script(*arguments, STUB_OBJECTS="data-postgres-0")
            self.assertEqual(code, expected, output)
            self.assertEqual(self.verbs(calls), [] if expected else ["exec"] + ["create"] * 6)  # the database too
            self.assertEqual("--rotate all" in output, expected == 1, output)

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
        self.assertEqual(self.stored()["redis-secrets"]["REDIS_PASSWORD"], self.stored()["worker-secrets"]["REDIS_PASSWORD"])

    def changed(self, group: str, **env: str) -> tuple[set[str], dict, dict, list[tuple[list[str], str]]]:
        self.run_script()
        before = self.stored()
        code, output, calls = self.run_script("--rotate", group, **env)
        self.assertEqual(code, 0, output)
        after = self.stored()
        return {f"{n}/{k}" for n in after for k in after[n] if after[n][k] != before[n][k]}, before, after, calls

    def test_rotating_the_database_passwords(self) -> None:
        objects = "data-postgres-0 backend worker redis watchdog"
        changed, _, after, calls = self.changed("postgres", STUB_OBJECTS=objects)
        self.assertEqual(changed, {"postgres-secrets/POSTGRES_PASSWORD", "postgres-secrets/POSTGRES_APP_PASSWORD",
                                   "postgres-secrets/POSTGRES_MIGRATION_PASSWORD", "backend-secrets/POSTGRES_PASSWORD",
                                   "migrate-secrets/POSTGRES_MIGRATION_PASSWORD", "worker-secrets/POSTGRES_PASSWORD",
                                   "postgres-secrets/WATCHDOG_POSTGRES_PASSWORD", "watchdog-secrets/WATCHDOG_POSTGRES_PASSWORD"})  # fmt: skip
        self.assertEqual(self.verbs(calls)[0], "exec")  # the database first: repeating repairs a broken-off run
        sql = next(text for arguments, text in calls if arguments[2] == "exec").splitlines()
        self.assertIn("log_min_error_statement = 'panic'", sql[0])
        self.assertIn(f"ALTER ROLE eshop_migrator PASSWORD '{after['migrate-secrets']['POSTGRES_MIGRATION_PASSWORD']}';", sql)
        self.assertEqual(len(sql), 5)
        restarted = [arguments[4] for arguments, _ in calls if arguments[2:4] == ["rollout", "restart"]]
        self.assertEqual(restarted, ["deployment/worker", "deployment/backend", "deployment/watchdog"])

    def test_rotating_redis_restarts_the_server_first(self) -> None:
        changed, _, _, calls = self.changed("redis", STUB_OBJECTS="backend worker redis")
        self.assertEqual(changed, {f"{n}-secrets/REDIS_PASSWORD" for n in ("redis", "backend", "worker")}
                         | {f"{n}-secrets/WATCHDOG_REDIS_PASSWORD" for n in ("redis", "watchdog")})  # fmt: skip
        restarted = [arguments[4] for arguments, _ in calls if arguments[2:4] == ["rollout", "restart"]]
        self.assertEqual(restarted, ["deployment/redis", "deployment/worker", "deployment/backend"])

    def test_rotating_keys_keeps_the_old_sealing_keys(self) -> None:
        changed, before, after, _ = self.changed("keys")
        self.assertEqual({item.split("/")[1] for item in changed},
                         {"LOG_PSEUDONYM_KEY", "AI_KEY_SALT", "MFA_ENCRYPTION_KEY", "NOTIFICATION_ENCRYPTION_KEY"})  # fmt: skip
        for key in ("MFA_ENCRYPTION_KEY", "NOTIFICATION_ENCRYPTION_KEY"):
            new, old = after["backend-secrets"][key].split(",")
            self.assertEqual(old, before["backend-secrets"][key])
            self.assertNotEqual(new, old)
        self.assertNotIn(before["backend-secrets"]["AI_KEY_SALT"], after["backend-secrets"]["AI_KEY_SALT"])

    def steps(self, calls: list[tuple[list[str], str]]) -> list[str]:
        """What was changed, in order: the Secret or the workload."""
        return [json.loads(text)["metadata"]["name"] if arguments[2] in ("create", "replace")
                else " ".join(arguments[3:5]) for arguments, text in self.changes(calls)]  # fmt: skip

    def test_the_worker_can_open_mail_before_the_backend_seals_with_a_new_key(self) -> None:
        _, _, _, calls = self.changed("keys", STUB_OBJECTS="backend worker redis")
        self.assertEqual(self.steps(calls), ["worker-secrets", "restart deployment/worker", "status deployment/worker",
                                             "backend-secrets", "restart deployment/backend", "status deployment/backend"])  # fmt: skip

    def test_rotating_everything_changes_the_database_first_and_the_backend_last(self) -> None:
        _, _, _, calls = self.changed("all", STUB_OBJECTS="data-postgres-0 backend worker redis")
        restart = lambda name: [f"restart deployment/{name}", f"status deployment/{name}"]  # noqa: E731
        self.assertEqual(self.verbs(calls)[0], "exec")
        self.assertEqual(self.steps(calls)[1:], [
            "postgres-secrets", "redis-secrets", "watchdog-secrets", "migrate-secrets", "worker-secrets",
            *restart("redis"), *restart("worker"), "backend-secrets", *restart("backend")])  # fmt: skip

    def test_the_hint_names_one_command_that_repairs_everything(self) -> None:
        self.run_script()
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        for key, expected in (("REDIS_PASSWORD", "--rotate redis"), ("POSTGRES_PASSWORD", "--rotate all")):
            items["worker-secrets"]["data"][key] = base64.b64encode(b"another value").decode()
            self.write(items)
            code, output, calls = self.run_script(STUB_OBJECTS="data-postgres-0")
            self.assertEqual((code, self.verbs(calls), expected in output), (1, [], True), output)
        self.assertEqual(self.run_script("--rotate", "all", STUB_OBJECTS="data-postgres-0")[0], 0)
        self.assertEqual(self.run_script(STUB_OBJECTS="data-postgres-0")[1].count("unchanged"), 6)

    def test_the_proofs_have_their_own_namespace_and_no_other_is_possible(self) -> None:
        for arguments, namespace in (((), "eshop"), (("--namespace", "eshop-proofs"), "eshop-proofs")):
            _, _, calls = self.run_script(*arguments)
            self.assertEqual({call[1] for call, _ in calls}, {f"--namespace={namespace}"})
        self.assertEqual(self.run_script("--namespace", "kube-system")[::2], (2, []))

    def test_the_monitoring_gets_only_the_password_of_grafana(self) -> None:
        code, output, calls = self.run_script("--namespace", "monitoring")
        self.assertEqual((code, self.verbs(calls)), (0, ["create"]), output)
        self.assertEqual({name: set(data) for name, data in self.stored().items()},
                         {"grafana-secrets": {"GF_SECURITY_ADMIN_PASSWORD", "GF_SECURITY_SECRET_KEY"}})  # fmt: skip
        code, output, calls = self.run_script("--namespace", "monitoring", STUB_OBJECTS="grafana-secrets")
        self.assertEqual((code, self.verbs(calls)), (0, []), output)
        self.assertEqual(self.run_script("--namespace", "monitoring", "--rotate", "all")[::2], (2, []))

    def test_an_interrupted_rotation_loses_no_key(self) -> None:
        self.run_script()
        first = self.stored()["backend-secrets"]
        code, output, calls = self.run_script("--rotate", "keys", STUB_OBJECTS="backend worker",
                                              STUB_FAIL="rollout status deployment/worker")  # fmt: skip
        self.assertEqual(code, 1, output)
        halfway = self.stored()
        self.assertEqual(halfway["backend-secrets"], first)  # a backend that restarts now still seals with the old key
        key = "NOTIFICATION_ENCRYPTION_KEY"
        self.assertEqual(halfway["worker-secrets"][key].split(",")[1], first[key])
        code, output, _ = self.run_script("--rotate", "keys", STUB_OBJECTS="backend worker")
        self.assertEqual(code, 0, output)
        after = self.stored()
        self.assertEqual(after["backend-secrets"][key], after["worker-secrets"][key])
        self.assertLessEqual(set(halfway["worker-secrets"][key].split(",")), set(after["backend-secrets"][key].split(",")))

    def test_a_rotation_that_stopped_after_the_last_secret_is_noticed(self) -> None:
        """All Secrets agree by then, but Redis or its users may still run with the old password."""
        objects = "data-postgres-0 backend worker redis"
        self.run_script()
        for group, step in (("redis", "rollout restart deployment/redis"), ("redis", "rollout status deployment/backend"),
                            ("postgres", "rollout restart deployment/worker"), ("all", "rollout status deployment/backend")):
            with self.subTest(group=group, step=step):
                self.assertEqual(self.run_script("--rotate", group, STUB_OBJECTS=objects, STUB_FAIL=step)[0], 1)
                before = self.stored()
                code, output, calls = self.run_script(STUB_OBJECTS=objects)
                self.assertEqual((code, self.verbs(calls), self.stored()), (1, [], before))
                self.assertIn(f"stopped halfway ({group}). Repeat it: --rotate {group}", output)
                self.assertEqual(self.run_script("--rotate", group, STUB_OBJECTS=objects)[0], 0)
                self.assertEqual(self.run_script(STUB_OBJECTS=objects)[0], 0)

    def test_the_mark_comes_before_every_change_and_goes_after_the_last(self) -> None:
        self.run_script()
        _, _, calls = self.run_script("--rotate", "all", STUB_OBJECTS="data-postgres-0 backend worker redis")
        changing = [(arguments[2:4], text) for arguments, text in calls if arguments[2] != "get"]
        self.assertIn('"ConfigMap"', changing[0][1])
        self.assertEqual(changing[-1][0], ["delete", "configmap"])

    def test_another_rotation_does_not_hide_the_unfinished_one(self) -> None:
        objects = "data-postgres-0 backend worker redis"
        self.run_script()
        self.run_script("--rotate", "redis", STUB_OBJECTS=objects, STUB_FAIL="rollout restart deployment/redis")
        code, output, _ = self.run_script("--rotate", "keys", STUB_OBJECTS=objects)
        self.assertEqual((code, "still unfinished: --rotate redis" in output), (0, True), output)
        self.assertEqual(self.run_script(STUB_OBJECTS=objects)[0], 1)
        self.assertEqual(self.run_script("--rotate", "all", STUB_OBJECTS=objects)[0], 0)  # covers every group
        self.assertEqual(self.run_script(STUB_OBJECTS=objects)[0], 0)

    def test_keys_that_only_one_secret_holds_all_survive_a_rotation(self) -> None:
        self.run_script()
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        key, held = "NOTIFICATION_ENCRYPTION_KEY", {}
        for name in ("backend-secrets", "worker-secrets"):
            held[name] = base64.urlsafe_b64encode(name.ljust(32)[:32].encode()).decode()
            items[name]["data"][key] = base64.b64encode(held[name].encode()).decode()
        self.write(items)
        self.assertEqual(self.run_script()[0], 1)  # they disagree
        self.assertEqual(self.run_script("--rotate", "keys")[0], 0)
        for name in held:
            self.assertEqual(set(held.values()) - set(self.stored()[name][key].split(",")), set())

    def test_a_value_cut_in_half_is_hidden_too(self) -> None:
        for padding in range(355, 395, 5):  # moves the cut through the last value
            code, output, _ = self.run_script(STUB_FAIL="create", STUB_PADDING=str(padding))
            self.assertEqual((code, "(hidden)" in output), (1, True), padding)

    def before_the_watchdog(self) -> None:
        """The Secrets of a cluster from before SHOP-090."""
        self.run_script()
        items = json.loads((self.home / "secrets.json").read_text(encoding="utf-8"))
        del items["watchdog-secrets"], items["postgres-secrets"]["data"]["WATCHDOG_POSTGRES_PASSWORD"]
        del items["redis-secrets"]["data"]["WATCHDOG_REDIS_PASSWORD"]
        self.write(items)

    def test_a_database_from_before_the_watchdog_gets_its_account(self) -> None:
        """It was refused as a lost password, and the rotation that this named changed a role that did not exist."""
        for arguments in ((), ("--rotate", "postgres")):
            with self.subTest(arguments):
                self.before_the_watchdog()
                code, output, calls = self.run_script(*arguments, STUB_OBJECTS="data-postgres-0", STUB_READY="postgres-0")
                self.assertEqual(code, 0, output)
                self.assertIn("eshop_watchdog: account and rights are set", output)
                password = self.stored()["watchdog-secrets"]["WATCHDOG_POSTGRES_PASSWORD"]
                self.assertEqual(self.stored()["postgres-secrets"]["WATCHDOG_POSTGRES_PASSWORD"], password)
                sent = [text for call, text in calls if call[2] == "exec"]
                self.assertIn(f"\\set watchdog_password '{password}'", sent[1])
                self.assertIn("CREATE ROLE", sent[1])  # before `ALTER ROLE eshop_watchdog PASSWORD` of a rotation
                self.assertEqual(len(sent), 4 if arguments else 3)
                self.assertFalse([text for text in (sent[0], sent[2]) if password in text])
                users = [next(part for part in call if part.startswith("--username=")) for call, _ in calls if call[2] == "exec"]
                self.assertEqual(users[:3], ["--username=eshop_migrator", "--username=postgres", "--username=eshop_migrator"])

    def test_an_older_volume_is_named(self) -> None:
        self.run_script()
        for answer in ("open to everyone\n", ""):
            code, output, _ = self.run_script(STUB_OBJECTS="data-postgres-0", STUB_READY="postgres-0", STUB_OPEN=answer)
            self.assertEqual((code, 'docs/DEVELOPMENT.md, "An older volume"' in output), (0, bool(answer)), output)

    def test_an_account_with_more_rights_is_refused_before_anything_changes(self) -> None:
        self.run_script()
        before = self.stored()
        for arguments in ((), ("--rotate", "postgres")):
            code, output, calls = self.run_script(*arguments, STUB_OBJECTS="data-postgres-0", STUB_READY="postgres-0",
                                                  STUB_EXTRA="member: eshop_app and eshop_watchdog\nowns: \x1b[2Jx")  # fmt: skip
            self.assertEqual((code, self.stored(), self.verbs(calls)), (1, before, ["exec"]), output)
            self.assertIn("member: eshop_app", output)
            self.assertNotIn("\x1b", output)
            self.assertFalse([call for call, text in calls if '"ConfigMap"' in text])  # no mark of a rotation either

    def test_the_account_is_repaired_without_a_new_value_and_only_in_a_running_database(self) -> None:
        self.run_script()
        before = self.stored()
        code, output, calls = self.run_script(STUB_OBJECTS="data-postgres-0", STUB_READY="postgres-0")
        self.assertEqual((code, self.verbs(calls), self.stored()), (0, ["exec"] * 3, before), output)
        for objects, said in (("data-postgres-0", True), ("", False)):
            code, output, calls = self.run_script(STUB_OBJECTS=objects)
            self.assertEqual((code, self.verbs(calls), "not checked" in output), (0, [], said), output)

    def test_a_failure_in_the_database_stores_no_new_secret(self) -> None:
        self.before_the_watchdog()
        before = self.stored()
        for command, sent in ((watchdog_account.AS_OWNER, False), (watchdog_account.SUPERUSER, True)):  # only the second one gets a password
            with self.subTest(command):
                code, output, calls = self.run_script(STUB_OBJECTS="data-postgres-0", STUB_READY="postgres-0",
                                                      STUB_FAIL=" ".join(["exec -i postgres-0 --", *command]))  # fmt: skip
                self.assertEqual((code, self.stored(), "(hidden)" in output), (1, before, sent), output)
                self.assertEqual("watchdog_password" in calls[-1][1], sent)
                self.assertNotRegex(output, r"[0-9a-f]{48}")

    def test_a_failing_kubectl_shows_no_value(self) -> None:
        for verb, args in (("create", ()), ("exec", ("--rotate", "all"))):
            code, output, calls = self.run_script(*args, STUB_FAIL=verb, STUB_OBJECTS="" if not args else "data-postgres-0")
            self.assertEqual((code, "(hidden)" in output, self.stored()), (1, True, {}), verb)
            self.assertTrue(any(text for _, text in calls))

    def test_other_clusters_are_refused(self) -> None:
        for context in ("docker-desktop", "kind-other", "arn:aws:eks:eu-west-1:1:cluster/eshop"):
            code, _, calls = self.run_script("--context", context)
            self.assertEqual((code, calls), (2, []), context)


if __name__ == "__main__":
    unittest.main()
