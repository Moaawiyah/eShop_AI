"""What is read from the cluster never decides which files are read or written on this computer, and the chart of another commit
cannot bring local files into it (scripts/gitops/deployed.py, SHOP-087). The comparison itself: tests/admission/test_verify_shop.py."""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import render
from cluster_proofs.core import REPO
from gitops import applications, deployed, repair, source

HERE = source.resolve(local="HEAD")


class Untrusted(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "precious"
        self.file.write_text("content", encoding="utf-8")

    def bad(self) -> list[str]:
        return [f"--output={self.file}", f"--remote={self.file}", "--exec=x", HERE.commit[:12], "main", "HEAD", "", HERE.commit.upper() + "G",
                HERE.commit + "\n", f"{HERE.commit}\n--output={self.file}", f"{HERE.commit}:docs", f"-{HERE.commit[1:]}"]  # fmt: skip

    def test_a_commit_is_nothing_but_a_whole_hash(self) -> None:
        for commit in self.bad():
            with self.subTest(commit), self.assertRaises(source.Refused):
                source.Source(source.REPOSITORY, "main", commit)
            with self.subTest(commit), self.assertRaises(source.Refused):
                source.tag_at(commit)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "content")

    def test_only_the_known_repositories_and_branch_names(self) -> None:
        for url, branch in (("https://example.test/x.git", "main"), ("--upload-pack=x", "main"), (source.REPOSITORY, "--output=x"), (source.REPOSITORY, "a\nb")):
            with self.subTest(url=url, branch=branch), self.assertRaises(source.Refused):
                source.Source(url, branch, HERE.commit)

    def test_restore_uses_the_commit_of_this_computer_only(self) -> None:
        """An Application is written by Argo CD, so by whoever has taken it over."""
        for revision in [*self.bad(), "b" * 40, None]:
            application: dict[str, Any] = applications.wanted("eshop-app", HERE) | {"status": {
                "sync": {"revision": revision}, "operationState": {"phase": "Succeeded", "syncResult": {"revision": revision}}}}  # fmt: skip
            with self.subTest(revision), mock.patch.object(applications, "live", return_value=application), mock.patch.object(
                deployed, "compared") as compared, self.assertRaisesRegex(source.Refused, "repeat"):  # fmt: skip
                repair.restore(mock.Mock(), "eshop-app", HERE)
            compared.assert_not_called()
        self.assertEqual(self.file.read_text(encoding="utf-8"), "content")

    def test_the_value_files_come_from_this_checkout(self) -> None:
        with mock.patch.object(applications, "live", side_effect=AssertionError):
            self.assertIn("worker", [d["metadata"]["name"] for d in deployed.rendered("eshop-app", HERE)])


REASONS = {
    "a file of this computer": "absolute", "out of the folder": "outside", "a hard link": "absolute|outside|not found",
    "another folder of the commit": "link to .* is not allowed", "a file outside": "outside",
}  # fmt: skip


class Charts(unittest.TestCase):
    """The chart of a commit that nobody reviewed, for example of a test branch."""

    def archive(self, *extra: tarfile.TarInfo) -> bytes:
        run = subprocess.run(["git", "archive", HERE.commit, "deployment/helm", "deployment/docker"], cwd=REPO, capture_output=True, check=True)
        if not extra:
            return run.stdout
        buffer = io.BytesIO(run.stdout)
        with tarfile.open(fileobj=buffer, mode="a") as tar:
            for item in extra:
                tar.addfile(item, io.BytesIO(b"x" * item.size))
        return buffer.getvalue()

    def rendered(self, *extra: tarfile.TarInfo) -> list[Any]:
        git = mock.Mock(returncode=0, stdout=self.archive(*extra))
        with mock.patch.object(deployed, "archive", return_value=git.stdout):
            return deployed.rendered("eshop-app", HERE)

    @staticmethod
    def item(name: str, link: str = "", size: int = 0, kind: bytes = tarfile.SYMTYPE) -> tarfile.TarInfo:
        found = tarfile.TarInfo(name)
        found.size = size
        if link:
            found.type, found.linkname = kind, link
        return found

    def test_the_real_chart(self) -> None:
        self.assertGreater(len(self.rendered()), 5)

    def test_links_and_paths_that_leave_the_chart(self) -> None:
        chart = "deployment/helm/eshop-app"
        cases = {
            "a file of this computer": self.item(f"{chart}/files/x", "/etc/hosts"),
            "out of the folder": self.item(f"{chart}/files/x", "../../../../../../etc/hosts"),
            "a hard link": self.item(f"{chart}/files/x", "/etc/hosts", kind=tarfile.LNKTYPE),
            "another folder of the commit": self.item(f"{chart}/files/x", "../../../docker/redis"),
            "a file outside": self.item("../outside", size=1),
            "an absolute path": self.item(f"{tempfile.gettempdir()}/eshop-outside", size=1),
        }
        for name, extra in cases.items():
            with self.subTest(name), mock.patch.object(render, "template", side_effect=AssertionError("Helm ran")):
                if name == "an absolute path":  # is unpacked inside the folder, as tar does it, or refused; never outside
                    with self.assertRaises((source.Refused, AssertionError)):
                        self.rendered(extra)
                    self.assertFalse(Path(extra.name).exists())
                    continue
                with self.assertRaisesRegex(source.Refused, REASONS[name]) as refused:
                    self.rendered(extra)
                self.assertNotIn("header", str(refused.exception))


if __name__ == "__main__":
    unittest.main()
