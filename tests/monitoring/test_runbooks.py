"""What the runbooks tell an operator to do exists: workloads, commands, dashboards, log texts and reasons (SHOP-089). The
sentences themselves are for a reader to check."""

from __future__ import annotations

import json
import re
import unittest

import support
from monitoring import contract, manifests

PAGES = {path.name: path.read_text(encoding="utf-8") for path in (support.REPO / "docs" / "runbooks").glob("*.md")}
SOURCE = "\n".join(path.read_text(encoding="utf-8") for path in (support.REPO / "backend" / "app").rglob("*.py"))
SOURCE += (support.REPO / "frontend" / "src" / "lib" / "api" / "read-failures.ts").read_text(encoding="utf-8")
CHARTS = "\n".join(path.read_text(encoding="utf-8") for path in (support.REPO / "deployment" / "helm").rglob("*.yaml"))
# Of Kubernetes, not of this repository.
KUBERNETES = {"OOMKilled", "CrashLoopBackOff", "ErrImageNeverPull", "ErrImagePull", "ImagePullBackOff", "InvalidImageName",
              "CreateContainerConfigError", "CreateContainerError", "RunContainerError"}  # fmt: skip


def found(pattern: str) -> list[tuple[str, str]]:
    return [(page, match) for page, text in PAGES.items() for match in re.findall(pattern, text)]


class RunbookTests(unittest.TestCase):
    def test_workloads_exist(self) -> None:
        own = {f"{d['kind'].lower()}/{d['metadata']['name']}" for d in manifests.documents() if d["kind"] in ("Deployment", "StatefulSet")}
        shop = {f"deployment/{name}" for name in ("backend", "frontend", "worker", "watchdog", "redis", "mailpit")} | {"statefulset/postgres"}
        for name in shop:
            self.assertRegex(CHARTS, rf"name: {name.split('/')[1]}\b")
        names = found(r"\b((?:deployment|statefulset)/[\w-]+)(?![\w/-])")
        self.assertGreater(len(names), 10)
        for page, name in names:
            self.assertIn(name, own | shop, page)

    def test_commands_exist(self) -> None:
        script = (support.REPO / "scripts" / "cluster.sh").read_text(encoding="utf-8")
        inner = script + (support.REPO / "scripts" / "monitoring" / "__main__.py").read_text(encoding="utf-8")
        commands = found(r"`scripts/cluster\.sh ([a-z]+)(?: ([a-z]+))?")
        self.assertGreater(len(commands), 5)
        for page, (command, part) in ((page, match) for page, match in commands):  # type: ignore[misc]
            self.assertRegex(script, rf"(?m)^  {command}\)", page)
            if command == "monitoring":
                self.assertRegex(inner, rf"\b{part}\b", page)

    def test_a_changed_setting_reaches_the_cluster(self) -> None:
        """Argo CD installs a commit. `deploy` after a change in a file would do nothing."""
        for page, text in PAGES.items():
            self.assertNotRegex(text, r"cluster\.sh deploy(?! --local HEAD)", page)
            if re.search(r"values[\w-]*\.yaml", text):
                self.assertRegex(text, r"commit to `main`.*`scripts/cluster\.sh deploy --local HEAD`", page)

    def test_dashboards_and_panels_exist(self) -> None:
        boards = [json.loads(path.read_text(encoding="utf-8")) for path in (manifests.FOLDER / "grafana" / "dashboards").glob("*.json")]
        titles = {board["title"][2:] for board in boards}
        for page, title in found(r'[Dd]ashboard "([^"]+)"'):
            self.assertIn(title, titles, page)
        for page, title in found(r'panel "([^"]+)"'):
            self.assertIn(title, {panel["title"] for board in boards for panel in board["panels"]}, page)

    def test_log_texts_exist(self) -> None:
        for page, text in found(r'grep (?:-i )?"([^"]+)"') + found(r"log: `([A-Z][^`]+)`") + found(r"`([A-Z][a-z]+ not started)`"):
            self.assertIn(text, SOURCE, page)

    def test_reasons_and_settings_exist(self) -> None:
        for page, word in found(r"`([A-Za-z]+(?:_[a-z_]+|Error|BackOff|Name|Pull|Killed))`"):
            known = word in KUBERNETES or word in contract.OTHERS or re.search(rf"\b{word}\b", SOURCE)
            self.assertTrue(known or word.startswith("kubernetes_") or word == "worker_pool", f"{page}: {word}")
        for page, word in found(r"\b(FEATURE_[A-Z_]+|POSTGRES_[A-Z]+)\b"):
            self.assertIn(word, CHARTS + "".join(path.read_text(encoding="utf-8") for path in (support.REPO / "deployment").rglob("*.tpl")), page)

    def test_every_source_is_explained(self) -> None:
        rules = (manifests.FOLDER / "prometheus" / "alerts.yml").read_text(encoding="utf-8")
        for source in {*re.findall(r'"source", "(\w+)", "", ""', rules), "database", "budgets", "dependencies"}:
            self.assertIn(f"`{source}`", PAGES["MetricsSourceFailing.md"])

    def test_no_switch_that_does_not_exist(self) -> None:
        """The back office has pages for imports and jobs, and none for feature flags."""
        pages = {path.name for path in (support.REPO / "frontend" / "src" / "app" / "(admin)" / "admin").iterdir()}
        for page, name in found(r"Back office, (\w+)"):
            self.assertIn(name.lower(), pages, page)
        for page, text in PAGES.items():
            self.assertNotRegex(text, r"in the back office \(", page)


if __name__ == "__main__":
    unittest.main()
