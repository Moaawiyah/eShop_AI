"""Regression checks for the CI/CD pipeline (SHOP-080): fail-closed `CI result`, permissions,
untrusted pull requests, path filters and the publish conditions of images.yml (ADR-0025)."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
NEEDS_TOOLS = unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
PIPELINE = tuple(path.name for path in sorted(WORKFLOWS.glob("*.yml")))  # every workflow


def read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def jobs(name: str) -> dict[str, str]:
    body = read(name).split("\njobs:\n", 1)[1]
    parts = re.split(r"\n  ([a-z][a-z0-9-]*):\n", "\n" + body)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def run_block(job: str) -> str:
    run = job.split("        run: |\n", 1)[1].split("\n      - ", 1)[0]  # that step only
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
                   # OIDC token the Claude app exchange needs; grants no repository access.
                   "id-token: write": {("claude.yml", "claude"), ("claude-code-review.yml", "claude-review")},
                   # SARIF upload; GitHub caps it to read on fork and Dependabot pull requests.
                   "security-events: write": {("security.yml", j) for j in jobs("security.yml")}
                   | {("images.yml", j) for j in jobs("images.yml") if j.startswith(("scan-", "info-"))}
                   | {("image-security.yml", "scan")}}
        for name in PIPELINE:
            self.assertNotRegex(read(name).split("\njobs:\n", 1)[0], r"(?m)^permissions:[\s\S]*: write")
            for job, block in jobs(name).items():
                for permission in re.findall(r"\n\s+((?:[a-z-]+): write)", block):
                    self.assertIn((name, job), allowed.get(permission, set()), f"{name}/{job}: {permission}")

    def test_checkouts_do_not_persist_credentials(self) -> None:
        for path in WORKFLOWS.glob("*.yml"):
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
            "api-types", "e2e", "repository", "charts")

    def test_aggregator_needs_every_other_job(self) -> None:
        all_jobs = jobs("ci.yml")
        block = all_jobs.pop("ci-result")
        self.assertEqual(set(re.findall(r"^      - ([a-z0-9-]+)$", block.split("if: always()", 1)[0], re.M)),
                         set(all_jobs))
        self.assertEqual(set(all_jobs), set(self.JOBS))

    def test_every_gated_job_runs_on_push_manual_and_scheduled_events(self) -> None:
        for job, block in jobs("ci.yml").items():
            if job in ("changes", "repository", "charts", "ci-result"):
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
        self.assertFalse(passes("pull_request", {"charts": "skipped"}))
        self.assertFalse(passes("pull_request", skipped_all | {"changes": "failure"}, **none))
        self.assertFalse(passes("pull_request", skipped_all | {"changes": "skipped"}, **none))
        for bad in ("failure", "cancelled"):
            for job in self.JOBS:
                self.assertFalse(passes("pull_request", {job: bad}), f"{job}: {bad}")


class ChartJobTests(unittest.TestCase):
    def test_helm_is_installed_from_the_pin_after_a_checksum_check(self) -> None:
        job = jobs("ci.yml")["charts"]
        self.assertIn("source deployment/kubernetes/versions.env", job)
        self.assertIn('echo "${HELM_SHA256_linux_amd64}  $RUNNER_TEMP/$archive" | sha256sum --check --strict', job)
        self.assertLess(job.index("sha256sum"), job.index("tar -xzf"))
        self.assertIn("scripts/check_charts.sh", job)
        script = (WORKFLOWS.parents[1] / "scripts" / "check_charts.sh").read_text(encoding="utf-8")
        for step in ("helm lint --strict", "conform \"$out/rendered\"", "scripts/check_argocd.sh", "scripts/check_monitoring.sh", "tests/charts", "trivy_scan.sh\" config"):
            self.assertIn(step, script)
        self.assertNotIn("|| true", script)

    def test_every_part_has_its_own_job_with_the_same_limit(self) -> None:
        job = jobs("ci.yml")["charts"]
        script = (WORKFLOWS.parents[1] / "scripts" / "check_charts.sh").read_text(encoding="utf-8")
        parts = re.findall(r"^if wanted (\w+); then ", script, re.M)
        self.assertEqual(parts, ["charts", "argocd", "monitoring"])
        self.assertEqual(re.findall(r"^          - part: (\w+)$", job, re.M), parts)
        self.assertIn('scripts/check_charts.sh --only "${{ matrix.part }}"', job)
        self.assertIn("\n    timeout-minutes: 10\n", job)
        self.assertNotRegex(job, r"continue-on-error|exclude:|\n    if:")


class LogScanPathFilterTests(unittest.TestCase):
    """A pull request that changes only a module of the leak scanner must still run the scans."""

    SCANNER = "scripts/log_leak_scan.py"

    def scanner_modules(self) -> set[str]:
        """The scanner and every script it imports, directly or through another script."""
        scripts = WORKFLOWS.parents[1] / "scripts"
        found: set[str] = set()
        pending = [Path(self.SCANNER).stem]
        while pending:
            module = pending.pop()
            path = scripts / f"{module}.py"
            if module in found or not path.is_file():
                continue
            found.add(module)
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    pending += [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    pending.append(node.module)
        return {f"scripts/{module}.py" for module in found}

    def test_every_filter_that_lists_the_scanner_lists_its_imports(self) -> None:
        blocks = re.findall(
            r"^ {12}(\w+):\n((?:^ {14}- .+\n)+)", jobs("ci.yml")["changes"], re.M
        )
        filters = {name: set(re.findall(r"'([^']+)'", body)) for name, body in blocks}
        listing = {name: paths for name, paths in filters.items() if self.SCANNER in paths}
        self.assertEqual({"backend", "frontend", "e2e"}, set(listing))
        modules = self.scanner_modules()
        self.assertIn("scripts/log_leak_frames.py", modules)
        for name, paths in listing.items():
            self.assertEqual(set(), modules - paths, f"filter {name}")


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


class PublishedPlatformTests(unittest.TestCase):
    """The single PUBLISH_PLATFORMS switch (SHOP-083): arm64 is deferred but must be one line to restore."""

    def plan_outputs(self, platforms: str) -> tuple[int, dict[str, str]]:
        script = run_block(jobs("images.yml")["plan"])
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            out = repo / "out"
            out.write_text("", encoding="utf-8")
            env = {**os.environ, "EVENT": "pull_request", "REF": "refs/pull/1/merge", "REF_NAME": "1/merge",
                   "COMMIT": "0" * 40, "GITHUB_OUTPUT": str(out), "PLATFORMS": platforms}
            code = subprocess.run(["bash", "-c", script], env=env, cwd=repo, capture_output=True).returncode
            values = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines() if "=" in line)
            return code, values

    def test_the_switch_is_one_setting_and_defaults_to_amd64_only(self) -> None:
        text = read("images.yml")
        self.assertEqual(re.findall(r"^  PUBLISH_PLATFORMS: (.+?)(?: #.*)?$", text, re.M), ["amd64"])
        self.assertIn("CVE-2026-124747", text)
        self.assertEqual(len(re.findall(r"PUBLISH_PLATFORMS", text.split("\njobs:\n", 1)[0])), 3)

    @NEEDS_TOOLS
    def test_publish_set_equals_the_configured_platforms(self) -> None:
        code, values = self.plan_outputs("amd64")
        self.assertEqual((code, values["arches"], values["arm64"]), (0, "amd64", "false"))
        matrix = json.loads(values["matrix"])["include"]
        self.assertEqual({(m["image"], m["arch"]) for m in matrix}, {("backend", "amd64"), ("frontend", "amd64")})
        # Re-enabling arm64 is that one value: both architectures, both images, native arm64 runner.
        code, values = self.plan_outputs("amd64 arm64")
        self.assertEqual((code, values["arches"], values["arm64"]), (0, "amd64 arm64", "true"))
        matrix = json.loads(values["matrix"])["include"]
        self.assertEqual(len(matrix), 4)
        self.assertEqual({m["runner"] for m in matrix if m["arch"] == "arm64"}, {"ubuntu-24.04-arm"})

    @NEEDS_TOOLS
    def test_invalid_platform_settings_fail(self) -> None:
        for bad in ("arm64", "", "amd64 s390x", "amd64 amd64", "amd64,arm64"):
            self.assertNotEqual(self.plan_outputs(bad)[0], 0, repr(bad))

    def test_arm64_gates_and_publishes_only_while_enabled(self) -> None:
        all_jobs = jobs("images.yml")
        for image in ("backend", "frontend"):
            self.assertIn("if: needs.plan.outputs.arm64 == 'true'", all_jobs[f"scan-{image}-arm64"])
            info = all_jobs[f"info-{image}-arm64"]
            self.assertIn("needs.plan.outputs.arm64 != 'true'", info)
            self.assertIn("github.event_name != 'push'", info)  # never on the release tag run
            self.assertIn("high-gate: report", info)
            self.assertNotIn("export-image", info)
        gate = re.search(r"if: >-\n(.*?)\n    runs-on", all_jobs["publish-arch"], re.S).group(1)
        # amd64 scans always gate; an arm64 scan result is only consulted when arm64 is enabled.
        self.assertIn("scan-backend-amd64.result == 'success'", gate)
        self.assertRegex(gate, r"arm64 != 'true'\s+\|\| \(needs\.scan-backend-arm64\.result == 'success'")
        self.assertIn("matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}", all_jobs["publish-arch"])
        self.assertIn("ARCHES: ${{ needs.plan.outputs.arches }}", all_jobs["publish-manifest"])
        self.assertIn("ARCHES: ${{ needs.plan.outputs.arches }}", all_jobs["release-sbom"])

    def test_informational_arm64_jobs_gate_nothing_and_are_not_required_checks(self) -> None:
        all_jobs = jobs("images.yml")
        informational = {j for j in all_jobs if j.startswith("info-") or j == "arm64-note"}
        self.assertEqual(len(informational), 3)
        for job, block in all_jobs.items():
            needs = re.search(r"needs: \[?([^\n\]]+)\]?\n", block)
            names = {n.strip() for n in needs.group(1).split(",")} if needs else set()
            if job != "arm64-note":
                self.assertFalse(names & informational, f"{job} depends on an informational job")
        self.assertIn("arm64 not published: CVE-2026-124747 pending Alpine aarch64 fix", all_jobs["arm64-note"])
        for name in ("ci.yml", "security.yml"):
            self.assertNotIn("images.yml", read(name))
            self.assertNotIn("arm64", read(name).lower().replace("arm64 packages", ""))

    def test_amd64_scan_stays_fully_gated_and_no_exception_is_added(self) -> None:
        for image in ("backend", "frontend"):
            block = jobs("images.yml")[f"scan-{image}-amd64"]
            self.assertIn("high-gate: enforce", block)
            self.assertIn("export-image: true", block)
        exceptions = (WORKFLOWS.parents[1] / "security" / "exceptions.toml").read_text(encoding="utf-8")
        self.assertNotIn("124747", exceptions)


class PublishConditionTests(unittest.TestCase):
    def test_images_run_only_on_tags_manual_runs_and_pipeline_pull_requests(self) -> None:
        triggers = read("images.yml").split("\nconcurrency:", 1)[0]
        self.assertRegex(triggers, r"push:\n    tags: \[\"v\*\"\]\n")
        self.assertNotIn("branches: [main]\n  pull_request", triggers.split("pull_request:")[0])
        self.assertNotRegex(triggers.split("pull_request:")[0], r"push:\n    branches")
        self.assertIn("workflow_dispatch:", triggers)
        self.assertRegex(triggers.split("pull_request:")[1], r"paths:\n(      - \"[^\"]+\"\n)+")

    def test_only_publish_jobs_log_in_push_and_use_the_release_environment(self) -> None:
        publishing = {"publish-arch", "publish-manifest"}
        for job, block in jobs("images.yml").items():
            for needle in ("login-action", "packages: write", "scripts/publish_images.sh"):
                self.assertEqual(needle in block, job in publishing, f"{job}: {needle}")
            self.assertEqual("environment: release" in block, job in publishing | {"release-sbom"}, job)
            if job in publishing:
                self.assertIn("needs.plan.outputs.publish == 'true'", block, job)
                self.assertIn("!cancelled()", block, job)
        everything = "".join(read(name) for name in ("ci.yml", "security.yml", "image-security.yml", "images.yml"))
        self.assertNotRegex(everything, r"docker push|imagetools create|push: true")
        self.assertNotIn("--clobber", read("images.yml"))

    def test_publish_uses_the_scanned_image_and_never_rebuilds(self) -> None:
        publish = jobs("images.yml")["publish-arch"]
        for needle in ("download-artifact", "docker load", "outputs.tar-sha256", "outputs.image-id", "sha256sum"):
            self.assertIn(needle, publish)
        self.assertNotIn("image-id.txt", read("images.yml") + read("image-security.yml"))
        for job in ("publish-arch", "publish-manifest", "release-sbom"):
            self.assertNotRegex(jobs("images.yml")[job], r"docker build(?!x)")
            self.assertNotIn("build-push-action", jobs("images.yml")[job])
        scans = [j for j in jobs("images.yml") if j.startswith("scan-")]
        self.assertEqual(len(scans), 4)  # no matrix: outputs of a matrix job are lost
        for job in scans:
            self.assertIn("export-image: true", jobs("images.yml")[job])
            self.assertNotIn("matrix", jobs("images.yml")[job])
        self.assertEqual(set(re.findall(r"needs: \[plan, (scan-[a-z0-9, -]+)\]", publish)[0].split(", ")), set(scans))

    def test_tags_are_immutable_and_never_latest(self) -> None:
        text = read("images.yml")
        self.assertNotRegex(text, r"[:\"' ]latest\b(?!-)")
        script = (WORKFLOWS.parents[1] / "scripts" / "publish_images.sh").read_text(encoding="utf-8")
        self.assertIn("published tags are immutable", script)
        self.assertIn("sha-$sha", script)

    @NEEDS_TOOLS
    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_plan_script_decides_publishing(self) -> None:
        script = run_block(jobs("images.yml")["plan"])
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()

            def git(*args: str) -> str:
                env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
                return subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True,
                                      check=True).stdout.strip()

            git("init", "-q", "-b", "main")
            git("commit", "-q", "--allow-empty", "-m", "a")
            git("commit", "-q", "--allow-empty", "-m", "b")
            on_main = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/main", on_main)  # what a full checkout provides
            git("switch", "-q", "-c", "side")
            git("commit", "-q", "--allow-empty", "-m", "unreviewed")
            off_main = git("rev-parse", "HEAD")

            def plan(event: str, ref: str, commit: str = on_main,
                     platforms: str = "amd64") -> tuple[int, dict[str, str]]:
                out = Path(tmp) / "output"
                out.write_text("", encoding="utf-8")
                env = {**os.environ, "EVENT": event, "REF": ref, "REF_NAME": ref.rsplit("/", 1)[-1],
                       "COMMIT": commit, "GITHUB_OUTPUT": str(out), "PLATFORMS": platforms}
                code = subprocess.run(["bash", "-c", script], env=env, cwd=repo, capture_output=True).returncode
                values = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
                return code, values

            code, values = plan("push", "refs/tags/v1.2.3")
            self.assertEqual((code, values["publish"], values["version"]), (0, "true", "1.2.3"))
            self.assertEqual(plan("push", "refs/tags/v1.0.0-rc.1")[1]["version"], "1.0.0-rc.1")
            self.assertEqual(plan("workflow_dispatch", "refs/heads/main")[1]["publish"], "true")
            self.assertEqual(plan("workflow_dispatch", "refs/heads/main")[1]["version"], "")
            self.assertEqual(plan("workflow_dispatch", "refs/tags/v2.0.0")[1]["publish"], "true")
            for event, ref in (("pull_request", "refs/pull/5/merge"), ("push", "refs/heads/main"),
                               ("workflow_dispatch", "refs/heads/feature/x")):
                self.assertEqual(plan(event, ref)[1]["publish"], "false", f"{event} {ref}")
            for tag in ("refs/tags/v1", "refs/tags/v1.2", "refs/tags/vnext", "refs/tags/v01.2.3"):
                self.assertNotEqual(plan("push", tag)[0], 0, tag)
            # A tag on a commit that is not on main never publishes, from a push or a manual run.
            for event in ("push", "workflow_dispatch"):
                code, values = plan(event, "refs/tags/v3.0.0", off_main)
                self.assertNotEqual(code, 0, event)
                self.assertNotEqual(values.get("publish"), "true", event)


if __name__ == "__main__":
    unittest.main()
