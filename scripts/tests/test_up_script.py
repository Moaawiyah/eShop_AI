"""One-command launcher and Compose overlays (SHOP-076).

The env-file tests run `scripts/up.sh --init-env-only` against a temporary env file (no Docker
needed). The Compose tests render the real files with `docker compose config` and are skipped when
Docker Compose is not installed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UP = REPO / "scripts" / "up.sh"
PASSWORDS = (
    "POSTGRES_PASSWORD",
    "POSTGRES_MIGRATION_PASSWORD",
    "POSTGRES_SUPERUSER_PASSWORD",
    "REDIS_PASSWORD",
)


def compose_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "compose", "version"], capture_output=True, check=False).returncode == 0


def read_env(path: Path) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line)
    return {key: value for key, value in pairs if not key.startswith("#")}


def run_up(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = {**os.environ, **(env or {})}
    return subprocess.run(["bash", str(UP), *args], capture_output=True, text=True, env=merged, check=False)


class UpScriptTests(unittest.TestCase):
    def test_help_and_unknown_arguments(self) -> None:
        self.assertEqual(run_up("--help").returncode, 0)
        self.assertNotEqual(run_up("nonsense").returncode, 0)
        self.assertNotEqual(run_up("local", "--nonsense").returncode, 0)

    def test_env_file_is_generated_once_with_private_random_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "local.env"
            first = run_up("--env-file", str(target), "--init-env-only", env={"FRONTEND_PORT": "13999"})
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            values = read_env(target)
            secrets = [values[name] for name in PASSWORDS]
            self.assertTrue(all(re.fullmatch(r"[0-9a-f]{48}", secret) for secret in secrets))
            self.assertEqual(len(set(secrets)), 4)
            self.assertEqual(len(values["NOTIFICATION_ENCRYPTION_KEY"]), 44)
            salt = values["AI_KEY_SALT"]  # 256 bits for the assistant key HMAC (SHOP-082)
            self.assertRegex(salt, r"^[0-9a-f]{64}$")
            self.assertNotIn(salt, secrets)
            self.assertNotIn(salt, first.stdout + first.stderr)
            self.assertEqual(values["FRONTEND_PORT"], "13999")
            self.assertEqual((values["FEATURE_AI_ASSISTANT"], values["LLM_PROVIDER"]), ("true", "mock"))
            self.assertIn("http://127.0.0.1:13999", values["ALLOWED_ORIGINS"])
            for secret in secrets:
                self.assertNotIn(secret, first.stdout + first.stderr)
            before = target.read_text(encoding="utf-8")
            second = run_up("--env-file", str(target), "--init-env-only")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), before)

    def test_existing_env_file_is_never_modified(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "mine.env"
            target.write_text("POSTGRES_PASSWORD=keep-me\n", encoding="utf-8")
            result = run_up("--env-file", str(target), "--init-env-only")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), "POSTGRES_PASSWORD=keep-me\n")

    def test_an_old_env_file_without_ai_key_salt_gets_a_clear_message(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "old.env"
            target.write_text("FEATURE_AI_ASSISTANT=true\nAI_KEY_SALT=\n", encoding="utf-8")
            result = run_up("--env-file", str(target))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("AI_KEY_SALT", result.stderr)

    def test_secrets_never_travel_in_an_argument_list(self) -> None:
        self.assertNotRegex(UP.read_text(encoding="utf-8"), r"awk\s+-v")

    def test_an_env_file_inside_the_repository_must_be_git_ignored(self) -> None:
        target = REPO / "scripts" / "tests" / "not-ignored.cfg"
        self.assertFalse(target.exists())
        result = run_up("--env-file", str(target), "--init-env-only")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not ignored by Git", result.stderr)
        self.assertFalse(target.exists())

    def test_purge_refuses_unexpected_projects_and_ignores_the_ambient_one(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            missing = str(Path(folder) / "missing.env")
            refused = run_up("down", "--purge", "--project", "other", "--env-file", missing)
            self.assertIn("--purge refuses project 'other'", refused.stderr)
            forced = run_up("down", "--purge", "--project", "other", "--force-project", "--env-file", missing)
            self.assertIn("no env file", forced.stderr)
            ambient = run_up("down", "--purge", "--env-file", missing, env={"COMPOSE_PROJECT_NAME": "Not Mine"})
            self.assertNotIn("refuses", ambient.stderr)  # the ambient name was not used
            self.assertIn("no env file", ambient.stderr)

    def test_down_accepts_a_mode(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            missing = str(Path(folder) / "missing.env")
            result = run_up("down", "test", "--env-file", missing)
            self.assertIn("no env file", result.stderr)
            self.assertNotIn("unknown", result.stderr)
            self.assertIn("unknown mode", run_up("down", "nonsense").stderr)

    def test_perf_mode_refuses_the_demo_seed(self) -> None:
        result = run_up("perf", "--seed")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("performance dataset", result.stderr)

    def test_no_mail_leaves_notifications_off(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "nomail.env"
            run_up("--env-file", str(target), "--no-mail", "--init-env-only")
            self.assertEqual(read_env(target)["FEATURE_NOTIFICATIONS"], "false")


@unittest.skipUnless(compose_available(), "Docker Compose not available")
class ComposeOverlayTests(unittest.TestCase):
    @staticmethod
    def render(*files: str, profiles: str = "") -> dict[str, dict]:
        env = {**os.environ, "COMPOSE_FILE": os.pathsep.join(files), "COMPOSE_PROFILES": profiles}
        with tempfile.TemporaryDirectory() as folder:
            env_file = Path(folder) / "render.env"
            text = (REPO / ".env.example").read_text(encoding="utf-8")
            env_file.write_text(text + "NOTIFICATION_ENCRYPTION_KEY=render-only\nAI_KEY_SALT=render-only\n", encoding="utf-8")
            out = subprocess.run(
                ["docker", "compose", "--env-file", str(env_file), "config", "--format", "json"],
                cwd=REPO, capture_output=True, text=True, env=env, check=True,
            )
        return json.loads(out.stdout)["services"]

    def test_perf_overlay_applies_the_pe1_limits_and_the_isolated_database(self) -> None:
        services = self.render("compose.yaml", "deployment/compose/compose.perf.yaml")
        expected = {  # PRD 14.1: vCPU, bytes
            "backend": (2, 2 * 1024**3),
            "worker": (1, 1024**3),
            "postgres": (2, 2 * 1024**3),
            "redis": (0.5, 512 * 1024**2),
            "frontend": (1, 1024**3),
        }
        for name, (cpus, memory) in expected.items():
            limits = services[name]["deploy"]["resources"]["limits"]
            self.assertEqual(float(limits["cpus"]), cpus, name)
            self.assertEqual(int(limits["memory"]), memory, name)
        for name in ("migrate", "backend", "worker"):
            self.assertEqual(services[name]["environment"]["POSTGRES_DB"], "eshop_perf", name)
        self.assertNotIn("mailpit", services)

    def test_realworld_overlay_shares_no_store_with_the_synthetic_stack(self) -> None:
        services = self.render("compose.yaml", "deployment/compose/compose.realworld.yaml")
        for name in ("migrate", "backend", "worker"):
            environment = services[name]["environment"]
            self.assertEqual(environment["CATALOG_PROFILE"], "realworld", name)
            self.assertEqual(environment["POSTGRES_DB"], "eshop_realworld", name)
            self.assertEqual(environment["REDIS_DB"], "1", name)
            self.assertEqual(environment["STORAGE_LOCAL_ROOT"], "/var/media/realworld", name)
        self.assertEqual(services["frontend"]["environment"]["CATALOG_PROFILE"], "realworld")
        self.assertEqual(services["postgres"]["environment"]["POSTGRES_APP_DB"], "eshop_realworld")
        # Only the worker may fetch, and only the reviewed Wikimedia photographs.
        self.assertNotIn("FEATURE_IMAGE_INGEST", services["backend"]["environment"])
        worker = services["worker"]["environment"]
        self.assertEqual(worker["INTEGRATION_ENABLED_PROVIDERS"], "image_ingest")
        self.assertEqual(worker["IMAGE_INGEST_ALLOWED_HOSTS"], "upload.wikimedia.org,thumb.wikimedia.org")
        self.assertEqual(list(json.loads(worker["GATEKEEPER_PROVIDERS"])), ["image_ingest"])
        mounts = [m.get("source", "") for s in services.values() for m in s.get("volumes", [])]
        self.assertFalse([m for m in mounts if ".local-data" in m])

    def test_every_other_stack_stays_synthetic(self) -> None:
        for overlay in ("deployment/compose/compose.perf.yaml", "tests/e2e/compose.e2e.yaml"):
            for name, service in self.render("compose.yaml", overlay).items():
                self.assertNotIn("CATALOG_PROFILE", service.get("environment") or {}, name)

    def test_test_overlay_runs_only_disposable_data_services(self) -> None:
        services = self.render("compose.yaml", "deployment/compose/compose.test.yaml")
        self.assertEqual(set(services), {"postgres", "redis"})
        self.assertEqual(services["postgres"]["tmpfs"], ["/var/lib/postgresql"])
        targets = [mount["target"] for mount in services["postgres"]["volumes"]]
        self.assertNotIn("/var/lib/postgresql", targets)

    def test_mailpit_is_optional_but_always_on_in_the_e2e_stack(self) -> None:
        self.assertNotIn("mailpit", self.render("compose.yaml"))
        self.assertIn("mailpit", self.render("compose.yaml", profiles="mail"))
        self.assertIn("mailpit", self.render("compose.yaml", "tests/e2e/compose.e2e.yaml"))


if __name__ == "__main__":
    unittest.main()
