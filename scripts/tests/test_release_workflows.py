"""Release wiring of the workflows: publish gate (m7-08), SBOM identity (rel-02), CI path filters
(m7-07), scan of released images (rel-05) and the rollback runbook (rel-01)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from fnmatch import fnmatch
from pathlib import Path

from test_ci_workflows import jobs, read, run_block

ROOT = Path(__file__).resolve().parents[2]
NEEDS_TOOLS = unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
# Stub registry: the index of a version tag and one image manifest per platform digest.
DOCKER = r"""#!/usr/bin/env bash
set -eu
[ "$1 $2 $3 $5" = "buildx imagetools inspect --raw" ] || exit 9
file="$STUB_REGISTRY/$(printf '%s' "$4" | tr '/:@' '___')"
[ -f "$file" ] || exit 1
cat "$file"
"""


def step(job: str, name: str) -> str:
    """The `run:` script of one named step of a job."""
    block = job.split(f"- name: {name}\n", 1)[1].split("\n      - name:", 1)[0]
    return "\n".join(line[10:] for line in block.split("        run: |\n", 1)[1].splitlines())


class PublishGateWiringTests(unittest.TestCase):
    def test_plan_checks_the_commit_before_anything_is_published(self) -> None:
        plan = jobs("images.yml")["plan"]
        self.assertIn("python3 scripts/release_gate.py", plan)
        self.assertIn("actions: read", plan)
        self.assertNotIn(": write", plan)
        gate = plan.split("python3 scripts/release_gate.py")[0].rsplit("- name:", 1)[1]
        self.assertIn("if: steps.plan.outputs.publish == 'true'", gate)
        self.assertNotIn("continue-on-error", plan)

    def test_no_publish_job_runs_after_a_failed_plan(self) -> None:
        # Outputs of a failed job are still set, so `publish == 'true'` alone is not enough.
        condition = jobs("images.yml")["publish-arch"].split("    runs-on:", 1)[0]
        self.assertIn("needs.plan.result == 'success'", condition)


class ReleaseSbomTests(unittest.TestCase):
    """Runs the collect step of `release-sbom` against a stub registry."""

    PUBLISHED = {"backend": "sha256:" + "1" * 64, "frontend": "sha256:" + "2" * 64}

    def collect(self, described: dict[str, str], arches: str = "amd64",
                published: str = "amd64") -> tuple[int, str, list[str]]:
        script = step(jobs("images.yml")["release-sbom"], "Collect the CycloneDX files of the published architectures")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg = root / "reg"
            reg.mkdir()
            (root / "docker").write_text(DOCKER, encoding="utf-8")
            (root / "docker").chmod(0o755)
            for image, config in self.PUBLISHED.items():
                repo, entries = f"ghcr.io/owner/eshop-ai-{image}", []
                for arch in published.split():
                    entry = "sha256:" + hashlib.sha256(f"{image}-{arch}".encode()).hexdigest()
                    entries.append({"digest": entry, "platform": {"os": "linux", "architecture": arch}})
                    (reg / re.sub(r"[/:@]", "_", f"{repo}@{entry}")).write_text(
                        json.dumps({"config": {"digest": config}}), encoding="utf-8")
                (reg / re.sub(r"[/:@]", "_", f"{repo}:1.2.3")).write_text(
                    json.dumps({"manifests": entries}), encoding="utf-8")
                props = [{"name": "aquasecurity:trivy:ImageID", "value": described[image]}] if described[image] else []
                for arch in arches.split():
                    report = root / "reports" / f"image-security-{image}-{arch}"
                    report.mkdir(parents=True)
                    (report / "sbom.cdx.json").write_text(
                        json.dumps({"metadata": {"component": {"properties": props}}}), encoding="utf-8")
            env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "STUB_REGISTRY": str(reg),
                   "RUNNER_TEMP": str(root), "ARCHES": arches, "OWNER": "Owner", "VERSION": "1.2.3"}
            result = subprocess.run(["bash", "-c", script], env=env, cwd=ROOT, capture_output=True, text=True)
            out = root / "sbom"
            return result.returncode, result.stdout, sorted(p.name for p in out.iterdir()) if out.exists() else []

    @NEEDS_TOOLS
    def test_sboms_of_the_published_images_are_collected(self) -> None:
        code, out, files = self.collect(self.PUBLISHED)
        self.assertEqual(code, 0, out)
        self.assertEqual(files, ["eshop-ai-backend-amd64.sbom.cdx.json", "eshop-ai-frontend-amd64.sbom.cdx.json"])

    @NEEDS_TOOLS
    def test_an_sbom_of_a_rebuilt_or_unnamed_image_fails_the_job(self) -> None:
        for bad in ("sha256:" + "d" * 64, ""):
            code, out, _ = self.collect({**self.PUBLISHED, "frontend": bad})
            self.assertNotEqual(code, 0, out)
            self.assertIn("::error::", out)

    @NEEDS_TOOLS
    def test_the_architecture_switch_still_works(self) -> None:
        code, out, files = self.collect(self.PUBLISHED, "amd64 arm64", "amd64 arm64")
        self.assertEqual((code, len(files)), (0, 4), out)
        code, out, _ = self.collect(self.PUBLISHED, "amd64 arm64", "amd64")  # arm64 was never published
        self.assertNotEqual(code, 0, out)
        self.assertIn("no single linux/arm64 image", out)

    def test_an_unreadable_registry_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docker = Path(tmp) / "docker"
            docker.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            docker.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
                   "REPO": "r", "VERSION": "1.2.3", "ARCH": "amd64"}
            result = subprocess.run(["bash", str(ROOT / "scripts/verify_sbom.sh"), "sbom.json"], env=env,
                                    capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("::error::cannot read r:1.2.3", result.stdout + result.stderr)

    def test_the_job_has_read_access_to_the_repository_only_for_the_check(self) -> None:
        block = jobs("images.yml")["release-sbom"]
        self.assertIn("persist-credentials: false", block)
        self.assertNotIn("packages: write", block)


class CiPathFilterTests(unittest.TestCase):
    """Every repository file a path-filtered job reads or mounts must trigger that job (m7-07)."""

    FILTER_OF = {"backend-lint": "backend", "backend-tests": "backend", "backend-coverage": "backend",
                 "ai-evals": "backend", "frontend": "frontend", "e2e": "e2e"}

    def test_paths_used_by_a_job_are_in_its_filter(self) -> None:
        changes = jobs("ci.yml")["changes"].split("filters: |\n", 1)[1]
        filters: dict[str, list[str]] = {}
        for line in changes.splitlines():
            if match := re.match(r"^            (\w+):$", line):
                current = filters.setdefault(match[1], [])
            elif match := re.match(r"^              - '(.+)'$", line):
                current.append(match[1])
        for job, name in self.FILTER_OF.items():
            code = re.sub(r"(?m)^\s*#.*$", "", jobs("ci.yml")[job])
            for path in re.findall(r"(?:deployment|scripts)/[\w./-]*[\w]", code):
                probe = path + ("/x" if (ROOT / path).is_dir() else "")
                self.assertTrue(any(fnmatch(probe, g.replace("**", "*")) for g in filters[name]),
                                f"{job}: {path} is not in the '{name}' filter")


class ReleasedImageScanWorkflowTests(unittest.TestCase):
    def test_weekly_read_only_scan_of_the_releases(self) -> None:
        text = read("released-images.yml")
        self.assertRegex(text, r"schedule:\n    - cron:")
        self.assertIn("workflow_dispatch:", text)
        self.assertNotRegex(text, r": write|secrets\.|pull_request")
        self.assertIn("scripts/scan_released.sh", text)
        self.assertIn("gh release list", text)


class RollbackRunbookTests(unittest.TestCase):
    def section(self) -> str:
        text = (ROOT / "docs" / "releases" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
        return text.split("## 4. Rollback", 1)[1].split("\n## 5.", 1)[0]

    def test_rollback_starts_only_the_application_services(self) -> None:
        section = self.section()
        self.assertIn("up -d --no-deps --no-build --wait backend worker frontend", section)
        self.assertNotIn("previous tag, `scripts/up.sh", section)
        for needle in ("Can't locate revision", "db_backup.sh", "db_restore.sh", "not safe", "docker compose ls"):
            self.assertIn(needle, section)


if __name__ == "__main__":
    unittest.main()
