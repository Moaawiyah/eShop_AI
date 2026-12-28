"""Tests for scripts/log_leak_scan.py (SHOP-082; AC-036): leaks are found and masked."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import log_leak_scan  # noqa: E402
from log_leak_scan_canaries import canary, canary_hex  # noqa: E402

# Canaries are derived at run time (deterministic) so no secret-looking literal sits in the repo.
PASSWORD = canary("password", prefix="Cnry-Pw")
SESSION = canary("session")
BEARER = canary("bearer")
LONG_TOKEN = canary_hex("long-token", 40)


def run(lines: list[str], secrets: list[str]) -> tuple[int, str, dict]:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / "logs").mkdir()
        (root / "logs" / "app.log").write_text("\n".join(lines) + "\n")
        (root / "secrets.txt").write_text("\n".join(f"label\t{s}" for s in secrets) + "\n")
        report = root / "report.json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = log_leak_scan.main(
                [
                    "--secrets-file",
                    str(root / "secrets.txt"),
                    "--report",
                    str(report),
                    str(root / "logs"),
                ]
            )
        return code, out.getvalue(), json.loads(report.read_text())


class LogLeakScanTest(unittest.TestCase):
    def test_clean_logs_pass(self) -> None:
        lines = [
            '{"event": "sign_in_failed", "password": "[REDACTED]", "session_id": "[REDACTED]"}',
            '{"event": "request completed", "token_count": 5, "route": "/api/v1/auth/sign-in"}',
        ]
        code, _, report = run(lines, [PASSWORD])
        self.assertEqual((code, report["findings"], report["lines_scanned"]), (0, [], 2))

    def test_leaked_canaries_fail_and_are_masked(self) -> None:
        lines = [
            f'{{"event": "sign-in with password {PASSWORD}"}}',
            f'{{"event": "cookie eshop_session={SESSION}"}}',
            f'{{"event": "header Authorization: Bearer {BEARER}"}}',
        ]
        code, output, report = run(lines, [PASSWORD, SESSION, BEARER])
        self.assertEqual(code, 1)
        self.assertEqual({f["line"] for f in report["findings"]}, {1, 2, 3})
        for secret in (PASSWORD, SESSION, BEARER):
            self.assertNotIn(secret, output)
            self.assertNotIn(secret, json.dumps(report))
        self.assertIn("app.log:1", output)

    def test_generic_detectors_without_a_known_canary(self) -> None:
        cases = {
            "sensitive-key-value": "password=hunter2hunter2 for user",
            "bearer-token": "got Bearer abcDEF1234567890xyz from client",
            "session-cookie": f"Set-Cookie: eshop_session={SESSION}; Path=/",
            "long-token-near-key": f'{{"csrf": "{LONG_TOKEN}"}}',
            "private-key": "-----BEGIN PRIVATE KEY-----",
        }
        for detector, line in cases.items():
            with self.subTest(detector):
                code, output, report = run([line], [PASSWORD])  # none of the lines holds it
                self.assertEqual(code, 1)
                self.assertIn(detector, {f["detector"] for f in report["findings"]})
                self.assertNotIn("hunter2hunter2", output)

    def test_only_the_exact_mask_of_a_pydantic_secret_is_accepted(self) -> None:
        mask = "SecretStr('**********')"
        clean = f"settings = Settings(db_password={mask}, api_token={mask})"
        self.assertEqual(run([clean], [PASSWORD])[0], 0)
        for line in (
            "Settings(db_password=SecretStr('hunter2hunter2'))",
            "Settings(db_password=SecretStr('**********hunter2'))",
            f"db_password={mask}hunter2hunter2",
            "Settings(db_password='hunter2hunter2')",
            f"Settings(db_password={mask}, api_token='hunter2hunter2')",
            f"Settings(db_password={mask}, api_token=SecretStr('hunter2hunter2'))",
        ):
            with self.subTest(line):
                code, output, report = run([line], [PASSWORD])
                self.assertEqual((code, len(report["findings"])), (1, 1))
                self.assertNotIn("hunter2", output)
        self.assertEqual(run([f"{clean} {PASSWORD}"], [PASSWORD])[0], 1)

    def test_json_escaped_and_url_encoded_values_are_found(self) -> None:
        secret = 'pw"with/special chars-123'
        code, _, report = run(
            [json.dumps({"event": secret}), f"GET /x?q={secret.replace(' ', '%20')}"], [secret]
        )
        self.assertEqual((code, len(report["findings"])), (1, 1))

    def test_short_and_low_entropy_secrets_are_skipped_and_counted(self) -> None:
        code, _, report = run(["event short aaaaaaaaaaaa ok"], ["short", "aaaaaaaaaaaa"])
        self.assertEqual(
            (code, report["secrets_checked"], report["secrets_skipped_too_short"]), (2, 0, 2)
        )  # nothing left to search for is missing evidence, not a clean log

    def test_gitleaks_findings_are_merged_without_their_secret(self) -> None:
        stub = (
            "#!/bin/sh\n"
            'while [ $# -gt 0 ]; do [ "$1" = --report-path ] && out="$2"; shift; done\n'
            'echo \'[{"File":"/x/app.log","StartLine":7,"RuleID":"generic-api-key","Secret":"REDACTED"}]\' > "$out"\n'
        )
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "app.log").write_text("clean line\n")
            binary = root / "gitleaks-stub"
            binary.write_text(stub)
            binary.chmod(0o755)
            report = root / "r.json"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = log_leak_scan.main(["--gitleaks", str(binary), "--report", str(report), str(root / "app.log")])
        self.assertEqual(code, 1)
        self.assertIn("app.log:7: gitleaks [generic-api-key]", out.getvalue())

    def test_missing_input_is_a_usage_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(log_leak_scan.main(["/nonexistent/log-dir-082"]), 2)


if __name__ == "__main__":
    unittest.main()
