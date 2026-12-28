"""AC-036 evidence (SHOP-082): a canary in any source CI scans is found, and missing or empty
evidence fails. The source names are read from ci.yml, so a new one is covered automatically."""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from fnmatch import fnmatch
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "scripts"
sys.path.insert(0, str(SCRIPTS))
import log_leak_run  # noqa: E402
import log_leak_scan  # noqa: E402
from log_leak_scan_canaries import canary  # noqa: E402

CI = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
CANARY = canary("evidence")
SCAN_CALL = re.compile(r'run: scripts/ci_log_leak_scan\.sh "[^"]+/log-scan/([^"]+)" "[^"]+" "[^"]+" (.+)$', re.M)
SHARD = re.compile(r"id: ([a-z-]+)\n            sources: (.+)\n            args: (>-\n(?:              .+\n)+|.+\n)")


def shards() -> dict[str, tuple[list[str], list[str]]]:
    found = {}
    for name, sources, args in SHARD.findall(CI):
        found[name] = (sources.split(), args.replace(">-", "").split())
    return found


def scan_targets() -> dict[str, list[str]]:
    """Log directory of every CI scan step -> its expected sources."""
    targets: dict[str, list[str]] = {}
    for directory, sources in SCAN_CALL.findall(CI):
        sources = sources.split(" --secrets-file ")[0]
        if sources == "${{ matrix.sources }}":
            targets.update({name: spec[0] for name, spec in shards().items()})
        else:
            targets[directory] = sources.split()
    return targets


def scan(directory: Path, expected: list[str], secret: str | None = CANARY) -> tuple[int, str]:
    secrets = directory.parent / "secrets.txt"
    secrets.write_text(f"canary\t{secret}\n" if secret else "")
    arguments = ["--secrets-file", str(secrets), str(directory)]
    for name in expected:
        arguments += ["--expect", name]
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = log_leak_scan.main(arguments)
    return code, out.getvalue()


class ScanEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.logs = Path(temporary.name) / "logs"
        self.logs.mkdir()

    def fill(self, names: list[str]) -> None:
        for name in names:
            (self.logs / name).write_text("started\n")

    def test_ci_scans_every_source_of_the_suites(self) -> None:
        targets = scan_targets()
        self.assertEqual(
            set(targets),
            {*shards(), "ai-evals", "frontend", "scripts", "e2e-${{ matrix.id }}"},
        )
        self.assertEqual(targets["frontend"], ["vitest.log", "build.log"])
        self.assertEqual(targets["scripts"], ["unittest.log"])
        self.assertIn("playwright.log", targets["e2e-${{ matrix.id }}"])
        self.assertIn("browser-console.log", targets["e2e-${{ matrix.id }}"])
        for name, sources in targets.items():
            for source in sources:
                if source == "pytest-console.log" or source.endswith(("vitest.log", "playwright.log")):
                    self.assertIn(source, CI, name)

    def test_shards_that_spawn_the_worker_or_mcp_server_expect_their_output(self) -> None:
        owners = {
            "worker.log": ["tests/integration/test_worker_process.py"],
            "watchdog.log": ["tests/integration/test_watchdog_system.py"],
            "mcp-server.log": [
                "tests/integration/test_external_mcp_stdio.py",
                "tests/unit/test_mcp_launch.py",
            ],
        }
        for source, files in owners.items():
            for file in files:
                self.assertIn("capture_process_output(", (REPO / "backend" / file).read_text())
                for name, (sources, args) in shards().items():
                    paths = [a for a in args if not a.startswith("--")]
                    ignored = [a.split("=", 1)[1].strip("'") for a in args if a.startswith("--ignore")]
                    runs = any(file == p or file.startswith(p + "/") for p in paths) and not any(
                        fnmatch(file, pattern) for pattern in ignored
                    )
                    if runs:
                        self.assertIn(source, sources, f"shard {name} runs {file}")

    def test_the_end_to_end_list_names_every_compose_service(self) -> None:
        services: set[str] = set()
        for path in (REPO / "compose.yaml", REPO / "tests" / "e2e" / "compose.e2e.yaml"):
            body = path.read_text().split("\nservices:\n", 1)[1]
            body = re.split(r"\n(?=[a-z])", body, maxsplit=1)[0]
            services |= set(re.findall(r"^  ([a-z][a-z0-9-]*):", body, re.M))
        sources = scan_targets()["e2e-${{ matrix.id }}"]
        self.assertIn("E2E_BROWSER_LOG: ${{ runner.temp }}/log-scan/e2e-${{ matrix.id }}/browser-console.log", CI)
        expected = set(sources) - {"playwright.log", "browser-console.log", "seed.log"}
        self.assertIn('/e2e-${{ matrix.id }}/seed.log"', CI)
        self.assertIn('--secrets "$RUNNER_TEMP/log-scan-secrets/e2e-${{ matrix.id }}-env.txt"', CI)
        self.assertEqual(expected, {f"{name}.log" for name in services})

    def test_a_canary_in_each_source_is_found(self) -> None:
        for target, sources in scan_targets().items():
            for leaking in sources:
                with self.subTest(target=target, source=leaking):
                    self.fill(sources)
                    (self.logs / leaking).write_text(f"oops {CANARY}\n")
                    code, output = scan(self.logs, sources)
                    self.assertEqual(code, 1)
                    self.assertIn(f"logs/{leaking}:1: secret [canary]", output)
                    self.assertNotIn(CANARY, output)

    def test_each_missing_or_blank_source_fails(self) -> None:
        for target, sources in scan_targets().items():
            for source in sources:
                for content in (None, "", " \n\n", "\0\0\0\n\0"):
                    with self.subTest(target=target, source=source, content=content):
                        self.fill(sources)
                        if content is None:
                            (self.logs / source).unlink()
                        else:
                            (self.logs / source).write_text(content)
                        code, output = scan(self.logs, sources)
                        self.assertEqual(code, 2)
                        self.assertIn(source, output)
            shutil.rmtree(self.logs)
            self.logs.mkdir()

    def test_nothing_to_scan_or_nothing_to_search_for_fails(self) -> None:
        self.assertEqual(scan(self.logs, [])[0], 2)  # empty directory
        (self.logs / "app.log").write_text("")
        self.assertEqual(scan(self.logs, [])[0], 2)  # empty file
        (self.logs / "app.log").write_text("started\n")
        self.assertEqual(scan(self.logs, [])[0], 0)
        for secret in (None, "short"):
            code, output = scan(self.logs, [], secret)
            self.assertEqual(code, 2, secret)
            self.assertIn("no secret values", output)

    def test_every_secrets_file_must_hold_values(self) -> None:
        self.fill(["app.log"])
        suite, extra = self.logs.parent / "suite.txt", self.logs.parent / "env.txt"
        extra.write_text(f"env\t{CANARY}\n")
        for content, expected in (("", 2), ("x\tshort\n", 2), (f"s\t{canary('suite')}\n", 0)):
            suite.write_text(content)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = log_leak_scan.main(
                    ["--secrets-file", str(suite), "--secrets-file", str(extra), str(self.logs)]
                )
            self.assertEqual(code, expected, content)

    def test_an_env_file_records_its_secret_values_only(self) -> None:
        env, out = self.logs.parent / "stack.env", self.logs.parent / "values.txt"
        env.write_text(f"# PASSWORD=comment\nMFA_ENCRYPTION_KEY={CANARY}\nAPP_ENV=development\nAI_KEY_SALT=\n")
        self.assertEqual(log_leak_run.main(["--env-file", str(env), "--secrets", str(out)]), 0)
        self.assertEqual(out.read_text(), f"MFA_ENCRYPTION_KEY\t{CANARY}\n")


class CapturedRunTests(unittest.TestCase):
    def run_child(self, program: str, **environment: str) -> tuple[int, int, str]:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            logs, secrets = root / "logs", root / "private" / "secrets.txt"
            with mock.patch.dict(os.environ, environment), contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO())):
                status = log_leak_run.main(
                    ["--log", str(logs / "out.log"), "--secrets", str(secrets), "--", sys.executable, "-c", program]
                )
            self.assertEqual(secrets.stat().st_mode & 0o777, 0o600)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                scanned = log_leak_scan.main(["--secrets-file", str(secrets), "--expect", "out.log", str(logs)])
            return status, scanned, out.getvalue()

    def test_a_command_that_prints_a_canary_fails_the_scan(self) -> None:
        for name in log_leak_run.CANARY_NAMES:
            for stream in ("stdout", "stderr"):
                with self.subTest(name=name, stream=stream):
                    program = f"import os, sys; print(os.environ['LOG_LEAK_CANARY_{name}'], file=sys.{stream})"
                    status, scanned, output = self.run_child(program)
                    self.assertEqual((status, scanned), (0, 1))
                    self.assertIn(f"[LOG_LEAK_CANARY_{name}]", output)

    def test_a_printed_secret_of_the_environment_fails_the_scan(self) -> None:
        value = canary("environment")
        status, scanned, output = self.run_child("import os; print(os.environ['DEMO_PASSWORD'])", DEMO_PASSWORD=value)
        self.assertEqual((status, scanned), (0, 1))
        self.assertNotIn(value, output)

    def test_the_exit_status_is_kept_and_silence_is_not_a_pass(self) -> None:
        self.assertEqual(self.run_child("raise SystemExit(3)")[:2], (3, 2))
        self.assertEqual(self.run_child("print('ok')")[:2], (0, 0))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class CiWrapperTests(unittest.TestCase):
    def test_the_wrapper_needs_sources_and_fails_on_a_missing_one(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "logs").mkdir()
            (root / "logs" / "app.log").write_text("started\n")
            (root / "secrets.txt").write_text(f"canary\t{CANARY}\n")
            stub = root / "gitleaks"
            stub.write_text("#!/bin/sh\nexit 0\n")
            stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{root}{os.pathsep}{os.environ['PATH']}"}
            base = ["bash", str(SCRIPTS / "ci_log_leak_scan.sh"), str(root / "logs"),
                    str(root / "secrets.txt"), str(root / "report.json")]

            def status(*sources: str) -> int:
                return subprocess.run([*base, *sources], env=env, capture_output=True, check=False).returncode

            self.assertEqual(status("app.log"), 0)
            self.assertEqual(status(), 2)
            self.assertEqual(status("app.log", "worker.log"), 2)


if __name__ == "__main__":
    unittest.main()
