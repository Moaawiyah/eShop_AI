"""Third-party images and Claude plugin sources are fixed (SHOP-075, SHOP-082; m7-04, m7-10)."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
PINNED = re.compile(r"^[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}$")


def compose_files() -> list[Path]:
    found = [REPO / "compose.yaml", *REPO.glob("deployment/compose/*.yaml")]
    return found + sorted(REPO.glob("tests/e2e/compose*.yaml"))


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class ImagePinTests(unittest.TestCase):
    def test_every_third_party_compose_image_has_a_tag_and_a_digest(self) -> None:
        references = [
            (path.name, ref)
            for path in compose_files()
            for ref in re.findall(r"^\s+image:\s+(\S+)", read(path), re.M)
            if not ref.startswith(("eshop-ai-", "*"))  # built here
        ]
        self.assertGreaterEqual(len(references), 3)
        for name, ref in references:
            ref = re.sub(r"^\$\{\w+:-(.*)\}$", r"\1", ref)
            self.assertRegex(ref, PINNED, f"{name}: {ref}")

    def test_workflows_name_no_image_of_their_own(self) -> None:
        for path in WORKFLOWS:
            text = re.sub(r"(?m)^\s*#.*$", "", read(path))
            self.assertNotRegex(text, r"(?m)^\s+image:\s+[\w./-]+:\d", path.name)
            self.assertNotRegex(text, r"\b(?:postgres|redis|mailpit):\d", path.name)

    def test_ci_starts_its_services_from_the_compose_references(self) -> None:
        script = read(REPO / "scripts" / "ci_start_services.sh")
        for service in ("postgres", "redis"):
            self.assertIn(f"image {service}", script)
        self.assertEqual(read(REPO / ".github" / "workflows" / "ci.yml").count("run: scripts/ci_start_services.sh"), 2)

    def test_dependabot_updates_the_compose_images(self) -> None:
        self.assertIn("package-ecosystem: docker-compose\n    directory: /\n", read(REPO / ".github" / "dependabot.yml"))


class PluginSourceTests(unittest.TestCase):
    def test_no_workflow_loads_a_marketplace_or_plugin_source_without_a_fixed_commit(self) -> None:
        for path in WORKFLOWS:
            text = read(path)
            for source in re.findall(r"(?m)^\s+plugin_marketplaces:\s*(.+)$", text):
                self.assertNotIn("://", source, f"{path.name}: a URL follows the default branch")
                self.assertIn("runner.temp", source, f"{path.name}: the list must be written by the workflow")
                self.assertRegex(text, r"(?m)^\s+PLUGIN_SHA: [0-9a-f]{40}$", path.name)
                urls = re.findall(r'source: "(?:git-subdir|github|url)"', text)
                self.assertEqual(len(urls), text.count("sha: $sha"), f"{path.name}: every source is pinned")
            if "plugins:" in text:
                self.assertIn("@eshop-pinned", text, path.name)


if __name__ == "__main__":
    unittest.main()
