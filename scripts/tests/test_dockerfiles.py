"""Static hardening checks for the production Dockerfiles (SHOP-075).

They guard the properties that a build cannot show: pinned bases, a non-root user, health checks
and no secrets in `ENV`/`ARG`. The built images are verified in docs/evaluations/images-2026-12.md.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCKERFILES = ("backend/Dockerfile", "frontend/Dockerfile")
SECRET_WORDS = re.compile(r"(PASSWORD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY)", re.IGNORECASE)


def instructions(path: str) -> list[str]:
    """Dockerfile instructions with line continuations joined and comments dropped."""
    text = (REPO / path).read_text(encoding="utf-8").replace("\\\n", " ")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]


class DockerfileHardeningTests(unittest.TestCase):
    def test_every_external_image_is_pinned_by_digest(self) -> None:
        for path in DOCKERFILES:
            stages: set[str] = set()
            for line in instructions(path):
                if line.startswith("FROM "):
                    parts = line.split()
                    ref = parts[1]
                    if ref != "scratch" and ref not in stages:
                        self.assertRegex(ref, r"@sha256:[0-9a-f]{64}$", f"{path}: {ref}")
                    if "AS" in parts:
                        stages.add(parts[parts.index("AS") + 1])
                if line.startswith("COPY --from=") and "/" in line.split()[1].split("=", 1)[1]:
                    ref = line.split()[1].split("=", 1)[1]
                    self.assertRegex(ref, r"@sha256:[0-9a-f]{64}$", f"{path}: {ref}")

    def test_runtime_stage_is_non_root_with_a_health_check(self) -> None:
        for path in DOCKERFILES:
            lines = instructions(path)
            runtime = lines[next(i for i, line in enumerate(lines) if line.endswith("AS runtime")) :]
            users = [line for line in runtime if line.startswith("USER ")]
            self.assertTrue(users, path)
            self.assertNotIn(users[-1].split()[1], {"root", "0", "0:0"}, path)
            self.assertTrue(any(line.startswith("HEALTHCHECK ") for line in runtime), path)
            self.assertTrue(any(line.startswith("STOPSIGNAL ") for line in runtime), path)

    def test_no_secret_is_set_with_env_or_arg(self) -> None:
        for path in DOCKERFILES:
            for line in instructions(path):
                if line.startswith(("ENV ", "ARG ")):
                    self.assertIsNone(SECRET_WORDS.search(line), f"{path}: {line}")

    def test_runtime_images_do_not_install_packages(self) -> None:
        for path in DOCKERFILES:
            lines = instructions(path)
            runtime = lines[next(i for i, line in enumerate(lines) if line.endswith("AS runtime")) :]
            for line in runtime:
                self.assertNotRegex(line, r"apt-get install|apk add|pip install|npm (ci|install)", path)

    def test_run_steps_do_not_swallow_failures(self) -> None:
        """A bare `|| true` after an `&&` chain makes the whole chain optional (fails open)."""
        for path in DOCKERFILES:
            for line in instructions(path):
                if not line.startswith("RUN "):
                    continue
                self.assertNotRegex(line, r"\|\|", f"{path}: `||` in a RUN step: {line}")
                if ";" in line.replace("&&", ""):
                    self.assertRegex(line, r"^RUN (--\S+ )*set -[a-z]*e", f"{path}: `;` needs set -e: {line}")


if __name__ == "__main__":
    unittest.main()
