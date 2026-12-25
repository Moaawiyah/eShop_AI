"""Tests for scripts/check_skips.py (SHOP-078): the skip gates of the Playwright, tests/ai and script tests."""

from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_skips.py"
ALLOWLIST = ROOT / "tests" / "e2e" / "skip-allowlist.json"


def load_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_skips", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_skips = load_module()


def report(*tests: tuple[str, str, str]) -> dict:
    """A Playwright JSON report with one spec per (project, title, status)."""
    return {"suites": [{"file": "a.spec.ts", "suites": [{"specs": [
        {"title": title, "file": "a.spec.ts", "tests": [{"projectName": project, "status": status}]}
        for project, title, status in tests]}]}]}


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name: str, content: str | dict) -> Path:
        path = self.dir / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def run_main(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = check_skips.main(["check_skips.py", *args])
        return code, out.getvalue()


class PlaywrightGateTests(Base):
    def gate(self, tests: list[tuple[str, str, str]], allow: list[dict] | None = None) -> tuple[int, str]:
        allowlist = self.write("allow.json", {"skips": allow if allow is not None else [
            {"project": "mobile", "title": "drawer", "reason": "mobile only"}]})
        return self.run_main("playwright", "--allowlist", str(allowlist), str(self.write("r.json", report(*tests))))

    def test_allowlisted_skip_passes(self) -> None:
        code, _ = self.gate([("mobile", "drawer", "skipped"), ("desktop", "other", "expected")])
        self.assertEqual(code, 0)

    def test_unexpected_skip_fails(self) -> None:
        code, out = self.gate([("desktop", "concurrent checkouts", "skipped")])
        self.assertEqual(code, 1)
        self.assertIn("unexpected skip [desktop] concurrent checkouts", out)

    def test_allowlist_is_keyed_by_project(self) -> None:
        code, _ = self.gate([("desktop", "drawer", "skipped")])  # allowed on mobile only
        self.assertEqual(code, 1)

    def test_stale_allowlist_entry_fails(self) -> None:
        code, out = self.gate([("mobile", "drawer", "expected")])
        self.assertEqual(code, 1)
        self.assertIn("stale allowlist entry [mobile] drawer", out)

    def test_entry_for_a_test_not_in_this_report_is_not_stale(self) -> None:
        code, _ = self.gate([("desktop", "other", "expected")])  # another shard runs the allowlisted test
        self.assertEqual(code, 0)

    def test_flaky_tests_are_reported_but_pass(self) -> None:
        code, out = self.gate([("desktop", "wobbly", "flaky")], allow=[])
        self.assertEqual(code, 0)
        self.assertIn("flaky (passed on retry) [desktop] wobbly", out)

    def test_several_reports_are_combined(self) -> None:
        allow = self.write("allow.json", {"skips": []})
        first = self.write("1.json", report(("desktop", "a", "expected")))
        second = self.write("2.json", report(("ratelimit", "b", "skipped")))
        code, _ = self.run_main("playwright", "--allowlist", str(allow), str(first), str(second))
        self.assertEqual(code, 1)

    def test_unreadable_report_and_reasonless_entry_are_errors(self) -> None:
        allow = self.write("allow.json", {"skips": []})
        self.assertEqual(self.run_main("playwright", "--allowlist", str(allow), str(self.dir / "none.json"))[0], 2)
        bad = self.write("bad.json", {"skips": [{"project": "p", "title": "t", "reason": " "}]})
        self.assertEqual(self.run_main("playwright", "--allowlist", str(bad), str(self.write("r.json", report())))[0], 2)

    def test_committed_allowlist_matches_the_specs(self) -> None:
        entries = json.loads(ALLOWLIST.read_text(encoding="utf-8"))["skips"]
        self.assertTrue(entries)
        sources = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests" / "e2e" / "specs").glob("*.ts"))
        for entry in entries:
            self.assertTrue(entry["reason"].strip())
            self.assertIn(entry["project"], {"desktop", "mobile", "fallback", "ratelimit", "resilience"})
            self.assertIn(f'"{entry["title"]}"', sources, f"stale allowlist entry: {entry['title']}")

    def test_no_spec_skips_without_the_allowlist(self) -> None:
        """Every `test.skip(` in the specs is a conditional skip of an allowlisted title (no hidden skips)."""
        allowed = {e["title"] for e in json.loads(ALLOWLIST.read_text(encoding="utf-8"))["skips"]}
        titled = 0
        for path in (ROOT / "tests" / "e2e" / "specs").glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"^\s*test\.skip\(", text, flags=re.MULTILINE):
                titled += 1
                head = text[: match.start()]
                title = re.findall(r'^test\(\s*"([^"]+)"', head, flags=re.MULTILINE)[-1]
                self.assertIn(title, allowed, f"{path.name}: skip in '{title}' is not allowlisted")
        self.assertEqual(titled, len(allowed))


class JunitGateTests(Base):
    def junit(self, body: str) -> tuple[int, str]:
        return self.run_main("junit", str(self.write("j.xml", f"<testsuites><testsuite>{body}</testsuite></testsuites>")))

    def test_pass_and_strict_xfail_are_fine(self) -> None:
        code, out = self.junit(
            '<testcase classname="a" name="ok"/>'
            '<testcase classname="a" name="known"><skipped type="pytest.xfail" message="defect"/></testcase>'
        )
        self.assertEqual(code, 0)
        self.assertIn("strict-xfail=1", out)

    def test_any_other_skip_fails(self) -> None:
        code, out = self.junit('<testcase classname="a" name="x"><skipped type="pytest.skip" message="why"/></testcase>')
        self.assertEqual(code, 1)
        self.assertIn("unexpected skip a::x", out)

    def test_unparseable_report_is_an_error(self) -> None:
        self.assertEqual(self.run_main("junit", str(self.write("bad.xml", "<not xml")))[0], 2)


class NothingRanTests(Base):
    """A gate that saw no test proves nothing (m7-11)."""

    def test_empty_junit_report_is_an_error(self) -> None:
        empty = self.write("e.xml", "<testsuites><testsuite tests='0'/></testsuites>")
        ran = self.write("r.xml", "<testsuites><testsuite><testcase name='a'/></testsuite></testsuites>")
        for reports in ([empty], [ran, empty]):
            code, out = self.run_main("junit", *map(str, reports))
            self.assertEqual(code, 2, out)
            self.assertIn("no tests in", out)

    def test_empty_playwright_report_is_an_error(self) -> None:
        allow = self.write("allow.json", {"skips": [{"project": "mobile", "title": "drawer", "reason": "r"}]})
        ran = self.write("r.json", report(("desktop", "a", "expected")))
        for name, content in (("e.json", report()), ("bare.json", {"suites": []}), ("x.json", {})):
            code, out = self.run_main("playwright", "--allowlist", str(allow), str(ran), str(self.write(name, content)))
            self.assertEqual(code, 2, out)
        only_skips = self.write("s.json", report(("mobile", "drawer", "skipped")))
        self.assertEqual(self.run_main("playwright", "--allowlist", str(allow), str(only_skips))[0], 2)

    def test_unittest_log_with_no_tests_is_an_error(self) -> None:
        for log in ("\nRan 0 tests in 0.000s\n\nOK\n", "\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n"):
            self.assertEqual(self.run_main("unittest", str(self.write("u.txt", log)))[0], 2)


class UnittestGateTests(Base):
    def test_clean_log_passes(self) -> None:
        log = self.write("u.txt", "test_a (m.T.test_a) ... ok\n\nRan 1 test in 0.1s\n\nOK\n")
        self.assertEqual(self.run_main("unittest", str(log))[0], 0)

    def test_skip_fails_and_names_the_test(self) -> None:
        log = self.write("u.txt", "test_a (m.T.test_a) ... skipped 'needs jq'\n\nRan 1 test in 0.1s\n\nOK (skipped=1)\n")
        code, out = self.run_main("unittest", str(log))
        self.assertEqual(code, 1)
        self.assertIn("needs jq", out)

    def test_the_final_result_line_counts_not_the_output_of_a_test(self) -> None:
        log = self.write("u.txt", "unittest skipped=0\nOK\n\nRan 1 test in 0.1s\n\nOK (skipped=2)\n")
        self.assertEqual(self.run_main("unittest", str(log))[0], 1)
        log = self.write("u.txt", "unittest skipped=3\n\nRan 1 test in 0.1s\n\nOK\n")
        self.assertEqual(self.run_main("unittest", str(log))[0], 0)
        self.assertEqual(self.run_main("unittest", str(self.write("u.txt", "Ran 1 test in 0.1s\n")))[0], 2)

    def test_log_without_a_result_is_an_error(self) -> None:
        self.assertEqual(self.run_main("unittest", str(self.write("u.txt", "crash\n")))[0], 2)


class WorkflowWiringTests(unittest.TestCase):
    CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    def test_every_gate_is_wired_into_ci(self) -> None:
        self.assertIn("scripts/check_skips.py playwright --allowlist tests/e2e/skip-allowlist.json", self.CI)
        self.assertIn("scripts/check_skips.py junit", self.CI)
        self.assertIn("scripts/check_skips.py unittest", self.CI)
        self.assertIn("PLAYWRIGHT_JSON_OUTPUT_FILE", self.CI)


if __name__ == "__main__":
    unittest.main()
