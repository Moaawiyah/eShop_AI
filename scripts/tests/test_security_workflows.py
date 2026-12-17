"""Regression checks for the scanning setup (SHOP-079): pinned actions, job permissions, minimatch."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# claude.yml and claude-code-review.yml still use version tags (outside SHOP-079, reported to the
# owner); they join this list once pinned.
WORKFLOWS = [REPO / ".github" / "workflows" / n for n in ("ci.yml", "security.yml", "image-security.yml")]
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*(\S+)", re.MULTILINE)
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


class WorkflowHygieneTests(unittest.TestCase):
    def test_third_party_actions_are_pinned_to_a_commit_sha(self) -> None:
        for path in WORKFLOWS:
            for ref in USES.findall(path.read_text(encoding="utf-8")):
                if ref.startswith("./"):
                    continue
                self.assertRegex(ref, SHA, f"{path.name}: {ref} is not pinned to a full commit SHA")

    def test_security_jobs_declare_permissions(self) -> None:
        for name in ("security.yml", "image-security.yml"):
            text = (REPO / ".github" / "workflows" / name).read_text(encoding="utf-8")
            jobs = text.split("\njobs:\n", 1)[1]
            for job in re.split(r"\n  (?=[a-z][a-z-]*:\n)", "\n" + jobs)[1:]:
                self.assertIn("permissions:", job, f"{name}: job without permissions: {job.splitlines()[0]}")

    def test_trivy_is_pinned_by_digest(self) -> None:
        script = (REPO / "scripts" / "trivy_scan.sh").read_text(encoding="utf-8")
        self.assertRegex(script, r"aquasec/trivy@sha256:[0-9a-f]{64}")


class MinimatchAdvisoryTests(unittest.TestCase):
    """GHSA-3924-r96c-gp9w affects minimatch 11.0.6 to 11.0.9 (nested under shadcn and typescript-estree)."""

    def test_lockfile_has_no_affected_minimatch(self) -> None:
        lock = json.loads((REPO / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
        for path, meta in lock["packages"].items():
            if path.endswith("node_modules/minimatch") and meta["version"].startswith("11."):
                patch = int(meta["version"].split(".")[2])
                self.assertGreaterEqual(patch, 10, f"{path} is {meta['version']}")

    def test_overrides_pin_the_patched_range(self) -> None:
        pkg = json.loads((REPO / "frontend" / "package.json").read_text(encoding="utf-8"))
        for parent in ("@ts-morph/common", "@typescript-eslint/typescript-estree"):
            self.assertEqual(pkg["overrides"][parent]["minimatch"], "^11.0.10")


if __name__ == "__main__":
    unittest.main()
