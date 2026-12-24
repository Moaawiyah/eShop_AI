"""Regression checks for the scanning setup (SHOP-079): pinned actions, job permissions, minimatch."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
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


SECURITY_JOBS = ("changes", "gitleaks", "gitleaks-history", "exceptions", "pip-audit", "npm-audit",
                 "trivy-config", "image-backend", "image-frontend")


def security_result_block() -> str:
    text = (REPO / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    return text.split("\n  security-result:\n", 1)[1]


class SecurityResultFailClosedTests(unittest.TestCase):
    def test_aggregator_needs_every_other_job(self) -> None:
        text = (REPO / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
        jobs = set(re.findall(r"^  ([a-z][a-z-]*):\n", text.split("\njobs:\n", 1)[1], re.MULTILINE))
        jobs.discard("security-result")
        block = security_result_block()
        needs = set(re.findall(r"^      - ([a-z-]+)$", block.split("if: always()", 1)[0], re.MULTILINE))
        self.assertEqual(needs, jobs)
        self.assertEqual(needs, set(SECURITY_JOBS))

    @unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
    def test_evaluation_fails_closed(self) -> None:
        run = security_result_block().split("        run: |\n", 1)[1]
        script = "\n".join(line[10:] for line in run.splitlines())

        def passes(event: str, overrides: dict[str, str], images: str = "") -> bool:
            default = {j: "success" for j in SECURITY_JOBS}
            if event == "pull_request":
                default["gitleaks-history"] = "skipped"
            default.update(overrides)
            needs = {j: {"result": r, "outputs": {}} for j, r in default.items()}
            needs["changes"]["outputs"] = {"images": images}
            env = {**os.environ, "NEEDS": json.dumps(needs), "EVENT": event}
            return subprocess.run(["bash", "-c", script], env=env, capture_output=True).returncode == 0

        skip_images = {"image-backend": "skipped", "image-frontend": "skipped"}
        self.assertTrue(passes("push", {}))
        self.assertTrue(passes("pull_request", {}, images="true"))
        self.assertTrue(passes("pull_request", skip_images, images="false"))
        # Fail closed.
        self.assertFalse(passes("pull_request", {**skip_images, "changes": "failure"}))
        self.assertFalse(passes("pull_request", {**skip_images, "changes": "cancelled"}))
        self.assertFalse(passes("pull_request", {**skip_images, "changes": "skipped"}))
        self.assertFalse(passes("pull_request", skip_images, images="true"))  # skipped although images changed
        self.assertFalse(passes("push", skip_images))  # image scans never skip outside pull requests
        self.assertFalse(passes("push", {"gitleaks-history": "skipped"}))
        for job in SECURITY_JOBS:
            for result in ("failure", "cancelled"):
                self.assertFalse(passes("push", {job: result}), f"{job}={result}")
        for job in ("gitleaks", "exceptions", "pip-audit", "npm-audit", "trivy-config"):
            self.assertFalse(passes("pull_request", {job: "skipped"}), f"{job}=skipped")


class LockfileCoverageTests(unittest.TestCase):
    """Every committed npm lockfile is audited in CI and watched by Dependabot."""

    LOCKED = {p.split("/package-lock.json")[0] for p in subprocess.run(
        ["git", "ls-files", "*package-lock.json"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()}

    def test_npm_audit_covers_every_lockfile(self) -> None:
        text = (REPO / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
        job = text.split("\n  npm-audit:\n", 1)[1].split("\n  trivy-config:\n", 1)[0]
        audited = re.search(r"^        directory: \[(.+)\]$", job, re.MULTILINE)
        assert audited
        self.assertEqual({d.strip() for d in audited[1].split(",")}, self.LOCKED)
        self.assertIn("working-directory: ${{ matrix.directory }}", job)
        self.assertNotIn("continue-on-error", job)

    def test_dependabot_covers_every_lockfile(self) -> None:
        text = (REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        watched = set(re.findall(r"package-ecosystem: npm\n    directory: /(\S+)", text))
        self.assertEqual(watched, self.LOCKED)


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


class DomutilsAdvisoryTests(unittest.TestCase):
    """domutils up to 4.0.2 has High advisories; linkedom (Astryx CLI, development only) still asks for htmlparser2 10."""

    def test_lockfile_has_no_affected_domutils(self) -> None:
        lock = json.loads((REPO / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
        versions = {p: m["version"] for p, m in lock["packages"].items() if p.endswith("node_modules/domutils")}
        self.assertTrue(versions)
        for path, version in versions.items():
            self.assertGreaterEqual(tuple(map(int, version.split("."))), (4, 0, 3), f"{path} is {version}")

    def test_override_pins_the_patched_parser(self) -> None:
        pkg = json.loads((REPO / "frontend" / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg["overrides"]["linkedom"]["htmlparser2"], "^12.0.0")


if __name__ == "__main__":
    unittest.main()
