"""Regression checks for the CI/CD pipeline (SHOP-080): fail-closed `CI result`, permissions,
untrusted pull requests, path filters and the publish conditions of images.yml (ADR-0025)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
NEEDS_TOOLS = unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
# Third-party Claude app workflows: not part of SHOP-080 (no checkout credential or top-level
# permissions hardening yet; job permissions are read-only plus id-token). Reported, not modified.
NOT_IN_SCOPE = {"claude.yml", "claude-code-review.yml"}
PIPELINE = ("ci.yml", "images.yml", "image-security.yml", "security.yml")


def read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def jobs(name: str) -> dict[str, str]:
    body = read(name).split("\njobs:\n", 1)[1]
    parts = re.split(r"\n  ([a-z][a-z0-9-]*):\n", "\n" + body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def run_block(job: str) -> str:
    run = job.split("        run: |\n", 1)[1]
    return "\n".join(line[10:] for line in run.splitlines())


class PermissionsAndUntrustedInputTests(unittest.TestCase):
    def test_no_workflow_uses_pull_request_target_or_workflow_run(self) -> None:
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("pull_request_target", re.sub(r"(?m)^\s*#.*$", "", text), path.name)

    def test_pipeline_workflows_declare_read_only_defaults_and_job_permissions(self) -> None:
        for name in PIPELINE:
            text = read(name)
            self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n", f"{name}: top-level permissions")
            for job, block in jobs(name).items():
                self.assertIn("permissions:", block, f"{name}: job {job} has no permissions")

    def test_write_permissions_are_confined_to_publish_jobs(self) -> None:
        allowed = {"packages: write": {("images.yml", "publish-arch"), ("images.yml", "publish-manifest")},
                   "contents: write": {("images.yml", "release-sbom")},
                   # SARIF upload; GitHub caps it to read on fork and Dependabot pull requests.
                   "security-events: write": {("security.yml", j) for j in jobs("security.yml")}
                   | {("images.yml", "scan"), ("image-security.yml", "scan")}}
        for name in PIPELINE:
            self.assertNotRegex(read(name).split("\njobs:\n", 1)[0], r"(?m)^permissions:[\s\S]*: write")
            for job, block in jobs(name).items():
                for permission in re.findall(r"\n\s+((?:[a-z-]+): write)", block):
                    self.assertIn((name, job), allowed.get(permission, set()), f"{name}/{job}: {permission}")

    def test_checkouts_do_not_persist_credentials(self) -> None:
        for path in WORKFLOWS.glob("*.yml"):
            if path.name in NOT_IN_SCOPE:
                continue
            text = path.read_text(encoding="utf-8")
            for step in re.findall(r"uses: actions/checkout@[^\n]*\n((?:\s+with:\n(?:\s{10,}.*\n)+)?)", text):
                self.assertIn("persist-credentials: false", step, path.name)

    def test_secrets_are_only_the_github_token_in_the_publish_jobs(self) -> None:
        for name in ("ci.yml", "security.yml", "image-security.yml"):
            self.assertNotRegex(read(name), r"\$\{\{[^}]*secrets\.", name)
        for job, block in jobs("images.yml").items():
            secrets = re.findall(r"\$\{\{\s*secrets\.([A-Z_]+)", block)
            self.assertEqual(set(secrets), {"GITHUB_TOKEN"} if job.startswith("publish-") else set(), job)


class CiResultFailClosedTests(unittest.TestCase):
    JOBS = ("changes", "backend-lint", "backend-tests", "backend-coverage", "ai-evals", "frontend",
            "api-types", "e2e", "repository")

    def test_aggregator_needs_every_other_job(self) -> None:
        all_jobs = jobs("ci.yml")
        block = all_jobs.pop("ci-result")
        self.assertEqual(set(re.findall(r"^      - ([a-z0-9-]+)$", block.split("if: always()", 1)[0], re.M)),
                         set(all_jobs))
        self.assertEqual(set(all_jobs), set(self.JOBS))

    def test_every_gated_job_runs_on_push_manual_and_scheduled_events(self) -> None:
        for job, block in jobs("ci.yml").items():
            if job in ("changes", "repository", "ci-result"):
                self.assertNotIn("\n    if: needs.changes", block)
                continue
            self.assertRegex(block, r"\n    if: [^\n]*github\.event_name != 'pull_request'", job)

    @NEEDS_TOOLS
    def test_evaluation_fails_closed(self) -> None:
        script = run_block(jobs("ci.yml")["ci-result"])

        def passes(event: str, overrides: dict[str, str] | None = None, **changed: str) -> bool:
            results = {j: "success" for j in self.JOBS} | (overrides or {})
            needs = {j: {"result": r, "outputs": {}} for j, r in results.items()}
            needs["changes"]["outputs"] = {"backend": "true", "frontend": "true", "e2e": "true"} | changed
            env = {**os.environ, "NEEDS": json.dumps(needs), "EVENT": event}
            return subprocess.run(["bash", "-c", script], env=env, capture_output=True).returncode == 0

        none = {"backend": "false", "frontend": "false", "e2e": "false"}
        backend_skipped = dict.fromkeys(("backend-lint", "backend-tests", "backend-coverage", "ai-evals"), "skipped")
        skipped_all = backend_skipped | dict.fromkeys(("frontend", "api-types", "e2e"), "skipped")
        self.assertTrue(passes("push"))
        self.assertTrue(passes("pull_request"))
        self.assertTrue(passes("pull_request", skipped_all, **none))
        self.assertTrue(passes("pull_request", backend_skipped, backend="false", frontend="true", e2e="true"))
        # An unexpected skip never passes: push, manual runs, changed areas and missing outputs.
        self.assertFalse(passes("push", {"e2e": "skipped"}))
        self.assertFalse(passes("workflow_dispatch", {"backend-tests": "skipped"}))
        self.assertFalse(passes("schedule", skipped_all, **none))
        self.assertFalse(passes("pull_request", {"e2e": "skipped"}))
        self.assertFalse(passes("pull_request", {"api-types": "skipped"}, backend="true", frontend="false", e2e="false"))
        self.assertFalse(passes("pull_request", {"e2e": "skipped"}, **(none | {"e2e": ""})))
        self.assertFalse(passes("pull_request", {"repository": "skipped"}))
        self.assertFalse(passes("pull_request", skipped_all | {"changes": "failure"}, **none))
        self.assertFalse(passes("pull_request", skipped_all | {"changes": "skipped"}, **none))
        for bad in ("failure", "cancelled"):
            for job in self.JOBS:
                self.assertFalse(passes("pull_request", {job: bad}), f"{job}: {bad}")


class EndToEndShardTests(unittest.TestCase):
    def runs(self) -> list[str]:
        entries = re.findall(r"^            runs: (.+)$", jobs("ci.yml")["e2e"], re.M)
        return [part for entry in entries for part in entry.split(";")]

    def test_every_playwright_project_is_scheduled(self) -> None:
        config = (WORKFLOWS.parents[1] / "tests" / "e2e" / "playwright.config.ts").read_text(encoding="utf-8")
        projects = set(re.findall(r'^      name: "([a-z-]+)",$', config, re.M))
        self.assertTrue({"desktop", "mobile", "fallback", "ratelimit", "resilience"} <= projects)
        scheduled = re.findall(r"--project=([a-z-]+)", "\n".join(self.runs()))
        self.assertEqual(set(scheduled), projects, "a project of the Playwright config is not scheduled")
        self.assertEqual(sorted(p for p in scheduled if p != "desktop"), sorted(projects - {"desktop"}))
        # desktop is the only project that is sharded, and every shard of it is present.
        self.assertEqual(sorted(re.findall(r"--shard=(\d+)/(\d+)", "\n".join(self.runs()))), [("1", "2"), ("2", "2")])

    def test_disruptive_projects_run_alone_on_their_own_stack(self) -> None:
        entries = re.findall(r"^            runs: (.+)$", jobs("ci.yml")["e2e"], re.M)
        for entry in entries:
            if "ratelimit" in entry or "resilience" in entry:
                self.assertEqual(len(re.findall(r"--project=", entry)), 1, f"{entry}: must be alone in its job")
        for run in self.runs():
            if "ratelimit" in run or "resilience" in run:
                self.assertEqual(len(re.findall(r"--project=", run)), 1, run)
        # Each job has its own stack: the shards never share a Compose project or runner.
        self.assertIn("--no-deps", jobs("ci.yml")["e2e"])
        self.assertIn("matrix.id", jobs("ci.yml")["e2e"])


class GitleaksScopeTests(unittest.TestCase):
    def test_pull_request_scan_covers_history_of_head_only_and_all_refs_job_keeps_all(self) -> None:
        all_jobs = jobs("security.yml")
        self.assertIn('--log-opts="--full-history HEAD"', all_jobs["gitleaks"])
        self.assertNotIn("--all", all_jobs["gitleaks"].split("Scan history for secrets", 1)[1].split("run: |", 1)[1])
        self.assertIn('--log-opts="--all"', all_jobs["gitleaks-history"])
        self.assertIn("fetch-depth: 0", all_jobs["gitleaks"])


class PublishConditionTests(unittest.TestCase):
    def test_images_run_only_on_tags_manual_runs_and_pipeline_pull_requests(self) -> None:
        triggers = read("images.yml").split("\nconcurrency:", 1)[0]
        self.assertRegex(triggers, r"push:\n    tags: \[\"v\*\"\]\n")
        self.assertNotIn("branches: [main]\n  pull_request", triggers.split("pull_request:")[0])
        self.assertNotRegex(triggers.split("pull_request:")[0], r"push:\n    branches")
        self.assertIn("workflow_dispatch:", triggers)
        self.assertRegex(triggers.split("pull_request:")[1], r"paths:\n(      - \"[^\"]+\"\n)+")

    def test_only_publish_jobs_log_in_and_push(self) -> None:
        expected = {
            "publish-arch": {"docker push", "login-action", "packages: write"},
            "publish-manifest": {"imagetools create", "login-action", "packages: write"},
        }
        for job, block in jobs("images.yml").items():
            for needle in ("docker push", "login-action", "imagetools create", "packages: write"):
                self.assertEqual(needle in block, needle in expected.get(job, set()), f"{job}: {needle}")
            if job in expected:
                self.assertIn("if: needs.plan.outputs.publish == 'true'", block, job)
        self.assertNotIn("push: true", read("image-security.yml"))
        self.assertNotIn("docker push", read("security.yml") + read("ci.yml"))

    def test_publish_uses_the_scanned_image_and_never_rebuilds(self) -> None:
        publish = jobs("images.yml")["publish-arch"]
        for needle in ("download-artifact", "docker load", "image-id.txt", "needs: [plan, scan]"):
            self.assertIn(needle, publish)
        for job in ("publish-arch", "publish-manifest", "release-sbom"):
            self.assertNotRegex(jobs("images.yml")[job], r"docker build(?!x)")
            self.assertNotIn("build-push-action", jobs("images.yml")[job])
        self.assertIn("export-image: true", jobs("images.yml")["scan"])

    def test_tags_are_immutable_and_never_latest(self) -> None:
        text = read("images.yml")
        self.assertNotRegex(text, r"[:\"' ]latest\b(?!-)")
        self.assertIn("published tags are immutable", text)
        self.assertIn("sha-${{ github.sha }}", text)

    @NEEDS_TOOLS
    def test_plan_script_decides_publishing(self) -> None:
        script = run_block(jobs("images.yml")["plan"])

        def plan(event: str, ref: str) -> tuple[int, dict[str, str]]:
            out = Path(os.environ.get("TMPDIR", "/tmp")) / f"plan-output-{os.getpid()}"
            out.write_text("", encoding="utf-8")
            env = {**os.environ, "EVENT": event, "REF": ref, "REF_NAME": ref.rsplit("/", 1)[-1],
                   "GITHUB_OUTPUT": str(out)}
            code = subprocess.run(["bash", "-c", script], env=env, capture_output=True).returncode
            values = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
            out.unlink()
            return code, values

        code, values = plan("push", "refs/tags/v1.2.3")
        self.assertEqual((code, values["publish"], values["version"]), (0, "true", "1.2.3"))
        self.assertEqual(plan("push", "refs/tags/v1.0.0-rc.1")[1]["version"], "1.0.0-rc.1")
        self.assertEqual(plan("workflow_dispatch", "refs/heads/main")[1], {"publish": "true", "version": ""})
        self.assertEqual(plan("workflow_dispatch", "refs/tags/v2.0.0")[1]["publish"], "true")
        for event, ref in (("pull_request", "refs/pull/5/merge"), ("push", "refs/heads/main"),
                           ("workflow_dispatch", "refs/heads/feature/x")):
            self.assertEqual(plan(event, ref)[1]["publish"], "false", f"{event} {ref}")
        for tag in ("refs/tags/v1", "refs/tags/v1.2", "refs/tags/vnext", "refs/tags/v01.2.3"):
            self.assertNotEqual(plan("push", tag)[0], 0, tag)


if __name__ == "__main__":
    unittest.main()
