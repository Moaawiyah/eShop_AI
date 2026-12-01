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

    def test_backend_holds_only_the_application_password(self) -> None:
        self.assertEqual(self.secrets_of("backend"), {"dummy-app"})

    def test_migrate_holds_only_the_migration_password(self) -> None:
        self.assertEqual(self.secrets_of("migrate"), {"dummy-migrator"})

    def test_frontend_holds_no_database_password(self) -> None:
        self.assertEqual(self.secrets_of("frontend"), set())


if __name__ == "__main__":
    unittest.main()
