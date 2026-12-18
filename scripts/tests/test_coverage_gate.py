"""Tests for the per-module coverage gate (SHOP-080, AC-033)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import coverage_gate as gate  # noqa: E402


def entry(covered: int, statements: int) -> dict:
    return {"summary": {"covered_lines": covered, "num_statements": statements}}


class EvaluateTests(unittest.TestCase):
    modules = {"auth": ["app/modules/auth/*"], "pricing": ["app/core/shipping.py"]}

    def results(self, files: dict) -> dict[str, gate.ModuleResult]:
        return {r.name: r for r in gate.evaluate(files, self.modules)}

    def test_sums_statements_over_the_module_not_per_file(self) -> None:
        files = {"app/modules/auth/a.py": entry(10, 10), "app/modules/auth/b/c.py": entry(0, 10),
                 "app/core/shipping.py": entry(1, 1)}
        auth = self.results(files)["auth"]
        self.assertEqual((auth.covered, auth.statements, auth.percent), (10, 20, 50.0))

    def test_unmatched_pattern_and_empty_module_are_problems(self) -> None:
        result = self.results({"app/modules/auth/a.py": entry(1, 1)})["pricing"]
        self.assertTrue(result.problems)
        self.assertEqual(self.results({"app/modules/auth/a.py": entry(0, 0), "app/core/shipping.py": entry(1, 1)})
                         ["auth"].problems, ("no measured statements",))

    def test_exactly_the_threshold_passes_and_below_fails(self) -> None:
        for covered, expected in ((80, True), (79, False)):
            files = {"app/modules/auth/a.py": entry(covered, 100), "app/core/shipping.py": entry(1, 1)}
            _, ok = gate.render(gate.evaluate(files, self.modules), 80.0)
            self.assertIs(ok, expected)


class CliTests(unittest.TestCase):
    def run_gate(self, files: dict, config: str | None = None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp, "coverage.json")
            report.write_text(json.dumps({"files": files}), encoding="utf-8")
            summary = Path(tmp, "summary.md")
            args = [str(report), "--summary", str(summary)]
            if config is not None:
                cfg = Path(tmp, "modules.toml")
                cfg.write_text(config, encoding="utf-8")
                args += ["--config", str(cfg)]
            code = gate.main(args)
            return code, summary.read_text(encoding="utf-8") if summary.exists() else ""

    def test_real_module_map_covers_every_required_area(self) -> None:
        threshold, modules, roots, allowed = gate.load_config(gate.DEFAULT_CONFIG)
        self.assertEqual(threshold, 80.0)
        self.assertEqual(set(modules), {"auth", "pricing", "cart", "checkout", "inventory", "imports", "gatekeeper"})
        for patterns in modules.values():  # every pattern must match a real source file
            for pattern in patterns:
                self.assertTrue(list((REPO / "backend").glob(pattern)), f"stale pattern {pattern}")

    def test_every_file_under_a_critical_root_is_mapped_or_allowed(self) -> None:
        _, modules, roots, allowed = gate.load_config(gate.DEFAULT_CONFIG)
        files = {str(p.relative_to(REPO / "backend")): {} for root in roots
                 for p in (REPO / "backend" / root).rglob("*.py")}
        self.assertEqual(gate.find_unmapped(files, modules, roots, allowed), [])
        for path in allowed:
            self.assertIn(path, files, f"stale allowed entry {path}")

    def test_a_new_unmapped_file_fails_the_gate(self) -> None:
        config = 'threshold = 80\n[modules]\nauth = ["a/x.py"]\n[unmapped]\nroots = ["a"]\nallowed = ["a/ok.py"]\n'
        files = {"a/x.py": entry(10, 10), "a/ok.py": entry(0, 5)}
        self.assertEqual(self.run_gate(files, config)[0], 0)
        code, summary = self.run_gate(files | {"a/new_checkout.py": entry(0, 9)}, config)
        self.assertEqual(code, 1)
        self.assertIn("`a/new_checkout.py`", summary)
        self.assertEqual(gate.find_unmapped({"b/y.py": {}}, {"auth": ["a/x.py"]}, ["a/"], set()), [])

    def test_pass_writes_summary_and_fail_returns_one(self) -> None:
        config = 'threshold = 80\n[modules]\nauth = ["a/*"]\n'
        code, summary = self.run_gate({"a/x.py": entry(9, 10)}, config)
        self.assertEqual(code, 0)
        self.assertIn("| auth | 9 | 10 | 90.00% | pass |", summary)
        code, summary = self.run_gate({"a/x.py": entry(7, 10)}, config)
        self.assertEqual(code, 1)
        self.assertIn("FAIL below 80%", summary)

    def test_unreadable_or_invalid_input_fails_closed(self) -> None:
        self.assertEqual(gate.main(["/nonexistent/coverage.json"]), 2)
        self.assertEqual(self.run_gate({}, "threshold = 0\n[modules]\nauth = [\"a\"]\n")[0], 2)
        self.assertEqual(self.run_gate({}, "threshold = 80\n[modules]\n")[0], 2)
        self.assertEqual(self.run_gate({}, 'threshold = 80\n[modules]\nauth = ["a/*"]\n')[0], 1)


if __name__ == "__main__":
    unittest.main()
