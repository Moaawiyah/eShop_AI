#!/usr/bin/env python3
"""Per-module line coverage gate for the critical backend modules (SHOP-080, AC-033).

    python3 scripts/coverage_gate.py <coverage.json> [--config FILE] [--summary FILE]

Reads the JSON written by `coverage json` (run in `backend/`, so paths are relative to it) and
the module map in `scripts/coverage_critical_modules.toml`. Every module's statements are summed
over its files; the module fails below the threshold. Fails closed: an unreadable report, a
module without measured statements or a pattern that matches no file all fail the gate.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).with_name("coverage_critical_modules.toml")


@dataclass(frozen=True)
class ModuleResult:
    name: str
    covered: int
    statements: int
    problems: tuple[str, ...]

    @property
    def percent(self) -> float:
        return 100.0 * self.covered / self.statements if self.statements else 0.0


def load_config(path: Path) -> tuple[float, dict[str, list[str]]]:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    threshold = float(raw["threshold"])
    modules = {str(name): [str(p) for p in patterns] for name, patterns in raw["modules"].items()}
    if not 0 < threshold <= 100 or not modules or any(not patterns for patterns in modules.values()):
        raise ValueError("invalid coverage module configuration")
    return threshold, modules


def evaluate(files: dict[str, dict], modules: dict[str, list[str]]) -> list[ModuleResult]:
    results = []
    for name, patterns in modules.items():
        problems: list[str] = []
        matched: set[str] = set()
        for pattern in patterns:
            hits = {path for path in files if fnmatch.fnmatchcase(path, pattern)}
            if not hits:
                problems.append(f"pattern matches no measured file: {pattern}")
            matched |= hits
        summaries = [files[path]["summary"] for path in matched]
        covered = sum(int(s["covered_lines"]) for s in summaries)
        statements = sum(int(s["num_statements"]) for s in summaries)
        if not statements:
            problems.append("no measured statements")
        results.append(ModuleResult(name, covered, statements, tuple(problems)))
    return results


def render(results: list[ModuleResult], threshold: float) -> tuple[str, bool]:
    lines = [
        f"### Critical module line coverage (gate {threshold:g}% per module, AC-033)",
        "",
        "| Module | Covered | Statements | Line coverage | Result |",
        "|---|---:|---:|---:|---|",
    ]
    ok = True
    for r in results:
        passed = not r.problems and r.percent >= threshold
        ok &= passed
        verdict = "pass" if passed else "FAIL " + "; ".join(r.problems or (f"below {threshold:g}%",))
        lines.append(f"| {r.name} | {r.covered} | {r.statements} | {r.percent:.2f}% | {verdict} |")
    return "\n".join(lines) + "\n", ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path, help="coverage.json from `coverage json`")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--summary", type=Path, help="append the Markdown table to this file")
    args = parser.parse_args(argv)
    try:
        threshold, modules = load_config(args.config)
        files = json.loads(args.report.read_text(encoding="utf-8"))["files"]
        text, ok = render(evaluate(files, modules), threshold)
    except (OSError, KeyError, ValueError, TypeError) as error:
        print(f"coverage gate: cannot evaluate: {error!r}", file=sys.stderr)
        return 2
    print(text)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as handle:
            handle.write(text)
    if not ok:
        print("::error::A critical module is below the coverage gate, unmeasured or unmapped.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
