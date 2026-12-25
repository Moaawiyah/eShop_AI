"""Playwright source frames are hidden from the pattern detectors only, and only when exact (AC-036)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from test_log_leak_test_names import TOKEN, VALUE  # also puts scripts/ on the path

from log_leak_frames import E2E
from log_leak_scan import scan_file

SPEC = "specs/concurrency.spec.ts"
HELPER = "support/api.ts"
KEYED = "password: customer.password,"


def numbered(name: str, text: str) -> tuple[int, str]:
    lines = (E2E / name).read_text(encoding="utf-8").split("\n")
    return next((n, line) for n, line in enumerate(lines, 1) if text in line)


def findings(*lines: str, name: str = "playwright.log", needles=None) -> set[str]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {f.detector for f in scan_file(path, needles or {}, name)[1]}


class FrameTest(unittest.TestCase):
    def setUp(self) -> None:
        self.number, self.code = numbered(HELPER, KEYED)
        self.header = f"  1) [desktop] › {SPEC}:23:1 › a title "
        self.at = f"       at ../{HELPER}:{self.number}"
        self.frame = f"    > {self.number} | {self.code}"

    def test_an_exact_frame_of_the_named_file_is_ignored(self) -> None:
        self.assertEqual(findings(self.header, self.at, "", self.frame), set())

    def test_a_frame_of_the_test_file_needs_no_at_line(self) -> None:
        number, code = numbered("specs/admin-audit.spec.ts", "[admin.account.password]")
        header = "  1) [desktop] › specs/admin-audit.spec.ts:84:7 › a title "
        self.assertEqual(findings(header, f"      {number} | {code}"), set())

    def test_a_frame_that_differs_stays_scanned(self) -> None:
        for changed in (
            f"      {self.number} |     password: {TOKEN},",
            f"    > {self.number} | {self.code} // {TOKEN}",
            f"    > {self.number + 1} | {self.code}",
        ):
            self.assertTrue(findings(self.header, self.at, changed), changed[:20])

    def test_the_frame_must_belong_to_a_named_file_under_the_suite(self) -> None:
        self.assertTrue(findings(self.frame), "no file named")
        self.assertTrue(findings(self.header, self.frame), "another file")
        self.assertTrue(findings("       at ../../../scripts/x.ts:1", self.frame), "outside")

    def test_a_stack_line_or_a_retry_ends_the_named_file(self) -> None:
        for end in ("        at f (/w/tests/e2e/support/api.ts:52:29)", "    Retry #1 ----"):
            self.assertTrue(findings(self.header, self.at, end, self.frame), end)

    def test_only_the_playwright_log_has_frames(self) -> None:
        self.assertTrue(findings(self.header, self.at, self.frame, name="backend.log"))

    def test_the_value_search_sees_an_exact_frame(self) -> None:
        needles = {self.code.strip(): ("value", self.code.strip()), VALUE: ("value", VALUE)}
        self.assertEqual(findings(self.header, self.at, self.frame, needles=needles), {"secret"})


if __name__ == "__main__":
    unittest.main()
