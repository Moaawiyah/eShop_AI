"""Test names in runner output are not mistaken for secrets, and nothing else is hidden
(SHOP-082; AC-036)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import log_leak_scan  # noqa: E402
from log_leak_scan_canaries import canary, canary_hex  # noqa: E402
from log_leak_test_names import known_test_names  # noqa: E402

TOKEN = canary_hex("runner-token", 40)
VALUE = canary("runner-secret")
NAME = "test_a_printed_secret_of_the_environment_fails_the_scan"
FILE = "tests/integration/test_password_reset.py"
UNKNOWN = "test_this_name_is_defined_in_no_test_source_of_the_repo"


def detectors(line: str, runner: bool = True, needles: dict | None = None) -> set[str]:
    return {hit[0] for hit in log_leak_scan.scan_line(line, needles or {}, runner)}


class RunnerOutputTests(unittest.TestCase):
    def test_the_repository_names_are_collected(self) -> None:
        names = known_test_names()
        self.assertTrue({NAME, "test_log_leak_test_names", "RunnerOutputTests"} <= names)
        self.assertNotIn(UNKNOWN + "_x", names)
        self.assertFalse({"Token", "State", "Collector", "password", "token"} & names)

    def test_a_known_name_is_not_a_token_in_runner_output_only(self) -> None:
        for line in (
            f"0.12s call     {FILE}::{NAME}",
            f"test_checkouts_do_not_persist_credentials (test_ci_workflows.PermissionsAndUntrustedInputTests.{NAME}) ... ok",
            f"FAILED scripts/tests/test_log_leak_evidence.py::CapturedRunTests::{NAME}",
        ):
            self.assertEqual(detectors(line), set(), line)
        self.assertIn("long-token-near-key", detectors(f"credentials) ({NAME}", runner=False))

    def test_a_token_next_to_or_inside_a_line_with_a_name_is_still_found(self) -> None:
        for line in (
            f"{FILE}::{NAME} password={TOKEN}",
            f"{FILE}::{NAME} token {TOKEN}",
            f"0.1s call {FILE}::test_sigterm_stops_the_worker_process_cleanly[token={TOKEN}]",
            f"csrf_token={TOKEN} {NAME}",
            f"session {NAME} {TOKEN}",
            f"{NAME}: Authorization: Bearer {TOKEN}",
            f"token: {UNKNOWN}",
            f"0.1s call x.py::test_password_reset::{UNKNOWN}",
            f"0.1s call x.py::test_the_session_token[{TOKEN}]",
        ):
            self.assertTrue(detectors(line), line)

    def test_a_parameter_value_of_a_known_test_keeps_its_key(self) -> None:
        self.assertIn(NAME, known_test_names())
        self.assertIn("secret", NAME)
        self.assertIn("long-token-near-key", detectors(f"x.py::{NAME}[{TOKEN}]"))
        for short in ("asyncio", "a b", "asyncio-caller3-staff_echo-InsufficientScopeError"):
            self.assertEqual(detectors(f"0.1s call x.py::{NAME}[{short}]"), set(), short)

    def test_the_value_search_sees_the_whole_line(self) -> None:
        needles = {NAME: ("value", NAME), VALUE: ("value", VALUE)}
        self.assertEqual(detectors(f"{FILE}::{NAME}", needles=needles), {"secret"})
        self.assertIn("secret", detectors(f"{FILE}::test_x[{VALUE}]", needles=needles))

    def test_the_file_name_decides(self) -> None:
        for name, expected in (("pytest-console.log", False), ("unittest.log", False), ("pytest.log", True)):
            self.assertEqual(name not in log_leak_scan.RUNNER_LOGS, expected)


if __name__ == "__main__":
    unittest.main()
