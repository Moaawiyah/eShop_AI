"""Every end-to-end spec runs under the shared fixtures, which capture the browser's output for the
log leakage scan (SHOP-082; AC-036). A spec that used Playwright's own `test`, or started a browser
of its own, would be silently unscanned."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "tests" / "e2e"
SHARED = ("../support/fixtures", "../support/admin-fixtures")
IMPORT = re.compile(r"""^import\s+(type\s+)?([^;]*?)\s+from\s+["']([^"']+)["'];""", re.M | re.S)
OWN_BROWSER = re.compile(r"\b(chromium|firefox|webkit|_electron)\b\s*[.}]|\.launch(Persistent)?(Context|Server)?\(")
INDIRECT = re.compile(r"""(require\(|await\s+import\()\s*["']@?playwright|^export [^;]*from ["']@playwright""", re.M)


def bypasses(text: str) -> list[str]:
    """Why a spec or support file would escape the capture."""
    problems = []
    for type_only, names, source in IMPORT.findall(text):
        if not source.startswith(("@playwright/", "playwright")) or type_only:
            continue
        clause = names.strip()
        if not clause.startswith("{"):
            problems.append(f"default or namespace import of {source}")
        elif re.search(r"(?<![\w.])(?<!type )(test|chromium|firefox|webkit|_electron)\b", clause):
            problems.append(f"test or a browser type imported from {source}")
    if INDIRECT.search(text):
        problems.append("indirect use of Playwright")
    if OWN_BROWSER.search(text):
        problems.append("starts its own browser")
    return problems


class SharedFixtureTests(unittest.TestCase):
    def test_every_spec_takes_test_from_the_shared_fixtures(self) -> None:
        specs = sorted(E2E.glob("specs/**/*.ts"))
        self.assertGreater(len(specs), 30)
        for path in specs:
            imported = [
                source for type_only, names, source in IMPORT.findall(path.read_text(encoding="utf-8"))
                if not type_only and re.search(r"(?<![\w.])test\b", names)
            ]
            self.assertTrue(imported and set(imported) <= set(SHARED), f"{path.name}: {imported}")

    def test_no_spec_or_helper_escapes_the_capture(self) -> None:
        for path in sorted(E2E.glob("specs/**/*.ts")) + sorted(E2E.glob("support/**/*.ts")):
            if path.name != "fixtures.ts":
                self.assertEqual(bypasses(path.read_text(encoding="utf-8")), [], path.name)

    def test_the_check_detects_each_way_around_it(self) -> None:
        for text in (
            'import { test } from "@playwright/test";',
            'import { expect, test as plain } from "@playwright/test";',
            'import * as pw from "@playwright/test";',
            'import {\n  chromium,\n} from "@playwright/test";',
            'const { test } = require("@playwright/test");',
            'export { test } from "@playwright/test";',
            "const browser = await playwright.chromium.launch();",
        ):
            self.assertNotEqual(bypasses(text), [], text)
        self.assertEqual(bypasses('import { expect, type Page } from "@playwright/test";'), [])

    def test_the_shared_fixture_captures_and_the_admin_one_builds_on_it(self) -> None:
        fixtures = (E2E / "support" / "fixtures.ts").read_text(encoding="utf-8")
        self.assertIn('{ scope: "worker", auto: true }', fixtures)
        self.assertIn("captureBrowserOutput(browser", fixtures)
        admin = (E2E / "support" / "admin-fixtures.ts").read_text(encoding="utf-8")
        self.assertIn('test as base } from "./fixtures"', admin)



class PublishingTest(unittest.TestCase):
    """AC-036: CI records and publishes nothing that can hold a cookie, token or password."""

    def setUp(self) -> None:
        self.config = (E2E / "playwright.config.ts").read_text(encoding="utf-8")
        workflow = (E2E.parents[1] / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        e2e = workflow[workflow.index("\n  e2e:\n") : workflow.index("\n  repository:\n")]
        self.steps = e2e.split("\n      - ")

    def test_ci_records_no_trace_video_html_report_or_page_snapshot(self) -> None:
        for setting in (
            'trace: ci ? "off" :',
            'video: ci ? "off" :',
            '...(ci ? [] : ([["html"',
            'if (ci) process.env.PLAYWRIGHT_NO_COPY_PROMPT = "1";',
        ):
            self.assertIn(setting, self.config)

    def test_no_spec_records_on_its_own(self) -> None:
        own = re.compile(r"\b(trace|video)\s*:|recordHar|recordVideo|\.tracing\.|\.attach\(")
        for path in E2E.rglob("*.ts"):
            if "node_modules" not in path.parts and not path.name.endswith(".config.ts"):
                self.assertIsNone(own.search(path.read_text(encoding="utf-8")), path.name)

    def test_specs_that_show_two_factor_secrets_take_no_screenshot(self) -> None:
        shows = re.compile(r"Setup key|recovery codes|Show password", re.I)
        found = [p for p in (E2E / "specs").glob("*.ts") if shows.search(p.read_text("utf-8"))]
        self.assertGreaterEqual(len(found), 2)
        for path in found:
            self.assertIn('test.use({ screenshot: "off" });', path.read_text("utf-8"), path.name)

    def test_uploads_and_printed_logs_need_a_clean_scan(self) -> None:
        clean = "steps.log-scan.outcome == 'success'"
        for step in self.steps:
            report = "name: log-scan-report-" in step  # masked: no secret values
            prints = "compose --env-file \"$E2E_ENV_FILE\" logs" in step and "> " not in step
            if ("upload-artifact" in step and not report) or prints:
                self.assertIn(clean, step, step[:80])
            if "upload-artifact" in step:
                named = [x for x in step.split("with:")[1].split("\n") if not x.lstrip().startswith("#")]
                for unpublished in ("playwright-report", "e2e-json", "trace", ".webm", ".zip"):
                    self.assertNotIn(unpublished, "\n".join(named), unpublished)
                if "test-results" in step:
                    self.assertIn("tests/e2e/test-results/**/*.png", step)


if __name__ == "__main__":
    unittest.main()
