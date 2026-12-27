"""Nothing can hide a change of the cluster's content from the reader of a pull request (SHOP-086)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import render, sources, visible

PICTURE = "tests/charts/pictures/eshop-app.yaml"


class Visible(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        subprocess.run(["git", "init", "--quiet", str(self.root)], check=True)
        for name in visible.FOLDERS:
            shutil.copytree(render.REPO / name, self.root / name, symlinks=True)
        shutil.copy(render.REPO / ".gitattributes", self.root)

    def noticed(self, expected: str) -> None:
        found = visible.problems(self.root)
        self.assertTrue([text for text in found if expected in text], f"'{expected}' not noticed; found: {found}")

    def test_the_repository_passes(self) -> None:
        self.assertEqual(visible.problems(), [])
        self.assertEqual(visible.problems(self.root), [])

    def test_attributes_that_hide_a_change(self) -> None:
        top = (self.root / ".gitattributes").read_text(encoding="utf-8")
        for line, attribute in (("*.yaml -diff", "diff"), ("*.yaml binary", "binary"), ("tests/** linguist-generated=true", "linguist-generated"),
                                ("*.yaml linguist-vendored", "linguist-vendored"), ("*.yaml diff=other", "diff"), ("*.yaml filter=x", "filter"),
                                ("*.yaml working-tree-encoding=UTF-16", "working-tree-encoding")):  # fmt: skip
            with self.subTest(line=line):
                (self.root / ".gitattributes").write_text(f"{top}\n{line}\n", encoding="utf-8")
                self.noticed(f"{PICTURE}: Git attribute {attribute} is")
        (self.root / ".gitattributes").write_text(top, encoding="utf-8")
        for folder in ("tests", "tests/charts/pictures", "deployment/helm/eshop-app"):
            with self.subTest(folder=folder):
                nested = self.root / folder / ".gitattributes"
                nested.write_text("*.yaml -diff\n", encoding="utf-8")
                self.noticed(".yaml: Git attribute diff is unset")
                nested.unlink()
        (self.root / "deployment" / ".gitattributes").write_text("", encoding="utf-8")
        self.noticed("deployment/.gitattributes: attributes belong")

    def test_text_that_looks_different(self) -> None:
        for file in (PICTURE, "deployment/helm/eshop-app/values.yaml", "deployment/new.yaml"):
            path = self.root / file
            before = path.read_bytes() if path.exists() else b""
            for added, expected in ((" " * 201 + "x", "a line of"), ("\u202e", "character"), ("\u0430", "character"), ("\u00a0", "character"),
                                    ("\r", "character"), ("\t", "character"), ("\x1b[2K", "character"), ("\x00", "character")):  # fmt: skip
                with self.subTest(file=file, added=added):
                    path.write_bytes(before + b"# " + added.encode() + b"\n")
                    self.noticed(f"{file}: {expected}")
            path.write_bytes(before)


class Links(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(render.REPO / "deployment", self.root / "deployment", symlinks=True)
        self.chart = self.root / "deployment" / "helm" / "eshop-data"
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "x.yaml").write_text('{{ if .Release.IsUpgrade }}\nkind: Job\n{{ end }}\n', encoding="utf-8")

    def refused(self, name: str) -> None:
        self.assertTrue([p for p in sources.problems(self.chart) if p.startswith(f"eshop-data/{name}: link to")], name)

    def test_the_shared_files_are_the_only_links(self) -> None:
        self.assertEqual(sources.problems(self.chart), [])

    def test_other_links(self) -> None:
        for name, target in (("templates/more", self.outside), ("templates/x.yaml", self.outside / "x.yaml"),
                             ("files/more", self.outside), ("templates/gone.yaml", self.outside / "gone")):  # fmt: skip
            with self.subTest(name=name):
                (self.chart / name).symlink_to(target)
                self.refused(name)
                (self.chart / name).unlink()

    def test_a_shared_link_that_leads_elsewhere(self) -> None:
        link = self.chart / "templates" / "_pod.tpl"
        link.unlink()
        link.symlink_to(self.outside / "x.yaml")
        self.refused("templates/_pod.tpl")
        self.setUp()
        shared = self.root / "deployment" / "helm" / "shared" / "_pod.tpl"
        shared.rename(self.outside / "_pod.tpl")
        shared.symlink_to(self.outside / "_pod.tpl")
        self.refused("templates/_pod.tpl")
        self.setUp()
        (self.root / "deployment" / "docker" / "redis" / "more").symlink_to(self.outside)
        self.refused("files/redis")

    def test_a_linked_templates_folder(self) -> None:
        (self.chart / "templates").rename(self.outside / "templates")
        (self.chart / "templates").symlink_to(self.outside / "templates")
        self.refused("templates")


if __name__ == "__main__":
    unittest.main()
