"""Compose credential isolation (security review of M2, SHOP-022).

Renders the real `compose.yaml` with a throwaway `.env` in a temporary
directory and checks that each container receives only its own database
credential. Skipped when Docker Compose is not installed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DUMMY_ENV = {
    "POSTGRES_PASSWORD": "dummy-app",
    "POSTGRES_MIGRATION_PASSWORD": "dummy-migrator",
    "POSTGRES_SUPERUSER_PASSWORD": "dummy-superuser",
    "REDIS_PASSWORD": "dummy-redis",
    "MCP_POSTGRES_PASSWORD": "dummy-mcp-reader",
    "WATCHDOG_POSTGRES_PASSWORD": "dummy-watchdog-postgres",
    "WATCHDOG_REDIS_PASSWORD": "dummy-watchdog-redis",
}


def compose_available() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(["docker", "compose", "version"], capture_output=True, check=False)
    return probe.returncode == 0


@unittest.skipUnless(compose_available(), "Docker Compose not available")
class ComposeCredentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copy2(REPO / "compose.yaml", root / "compose.yaml")
            lines = [f"{key}={value}" for key, value in DUMMY_ENV.items()]
            (root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
            interpolated = subprocess.run(
                ["docker", "compose", "config", "--format", "json"],
                cwd=root, capture_output=True, text=True, check=True,
            )
        cls.services = json.loads(interpolated.stdout)["services"]

    def secrets_of(self, service: str) -> set[str]:
        environment = self.services[service].get("environment") or {}
        return {value for value in environment.values() if value in DUMMY_ENV.values()}

    def test_backend_holds_only_the_application_and_redis_passwords(self) -> None:
        self.assertEqual(self.secrets_of("backend"), {"dummy-app", "dummy-redis"})

    def test_migrate_holds_only_the_migration_password(self) -> None:
        self.assertEqual(self.secrets_of("migrate"), {"dummy-migrator"})

    def test_only_postgres_holds_the_mcp_reader_password(self) -> None:
        """SHOP-082: the MCP role belongs to the local stdio process, not to any container."""
        self.assertIn("dummy-mcp-reader", self.secrets_of("postgres"))
        for service in ("backend", "migrate", "worker", "frontend", "redis"):
            if service in self.services:
                self.assertNotIn("dummy-mcp-reader", self.secrets_of(service), service)

    def test_frontend_holds_no_database_password(self) -> None:
        self.assertEqual(self.secrets_of("frontend"), set())

    def test_redis_holds_only_the_passwords_of_its_own_users(self) -> None:
        self.assertEqual(self.secrets_of("redis"), {"dummy-redis", "dummy-watchdog-redis"})

    def test_no_application_container_holds_a_password_of_the_watchdog(self) -> None:
        """SHOP-090: its accounts belong to its own process; the stores only create them."""
        self.assertIn("dummy-watchdog-postgres", self.secrets_of("postgres"))
        for service in ("backend", "migrate", "worker", "frontend"):
            environment = self.services[service].get("environment") or {}
            for name in ("WATCHDOG_POSTGRES_PASSWORD", "WATCHDOG_REDIS_PASSWORD"):
                if service != "frontend":  # it reads no env file
                    self.assertEqual(environment[name], "", service)
                self.assertNotIn(DUMMY_ENV[name], environment.values(), service)

    def test_redis_is_local_only_and_restricted(self) -> None:
        redis = self.services["redis"]
        self.assertEqual({p.get("host_ip") for p in redis["ports"]}, {"127.0.0.1"})
        self.assertTrue(redis.get("read_only"))
        self.assertEqual(redis.get("user"), "redis")
        self.assertIn("ALL", redis.get("cap_drop", []))


if __name__ == "__main__":
    unittest.main()
