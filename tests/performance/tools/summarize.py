"""Medians of the three runs against the PRD thresholds, as JSON and Markdown tables.

Reads the per-run summaries written by run.sh from one directory and prints Markdown; the
`--output` JSON holds the same numbers. The pass rule of PRD 14.1 is "the median of three runs
meets every target". Run with `python3 -I`.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

TARGETS = [  # (label, requirement, group, limit in ms)
    ("Listing and search p95", "NFR-PERF-001", "list", 300),
    ("Product detail p95", "NFR-PERF-002", "detail", 200),
    ("Cart and checkout p95", "NFR-PERF-003", "cart", 500),
]


def load(directory: Path, pattern: str) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(directory.glob(pattern))]


def median(values: list[float]) -> float:
    return statistics.median(values)


def api_rows(runs: list[dict]) -> list[dict]:
    rows = []
    for label, requirement, group, limit in TARGETS:
        values = [r["groups"][group]["p95"] for r in runs]
        rows.append({"metric": label, "requirement": requirement, "limit": limit, "unit": "ms",
                     "runs": values, "median": median(values), "passed": median(values) <= limit})
    errors = [r["server_error_rate"] * 100 for r in runs]
    rows.append({"metric": "Server errors and timeouts", "requirement": "NFR-PERF-004", "limit": 1,
                 "unit": "%", "runs": errors, "median": median(errors), "passed": median(errors) < 1})
    return rows


def single_rows(directory: Path) -> list[dict]:
    rows = []
    ai = load(directory, "assistant-run*.json")
    if ai:
        values = [r["p95"] for r in ai]
        rows.append({"metric": "AI mock assistant p95", "requirement": "NFR-PERF-007", "limit": 1000,
                     "unit": "ms", "runs": values, "median": median(values), "passed": median(values) <= 1000})
    imports = load(directory, "import-run*.json")
    if imports:
        values = [r["end_to_end_rate_per_minute"] for r in imports]
        rows.append({"metric": "Import throughput (end to end)", "requirement": "AC-026 / NFR-PERF-009",
                     "limit": 1000, "unit": "records/min", "runs": values, "median": median(values),
                     "passed": median(values) >= 1000 and all(r["status"] == "succeeded" for r in imports)})
    return rows


def table(rows: list[dict]) -> str:
    lines = ["| Measure | Requirement | Run 1 | Run 2 | Run 3 | Median | Threshold | Result |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        op = ">=" if r["unit"] == "records/min" else ("<" if r["unit"] == "%" else "<=")
        cells = [f"{v:,.2f}" for v in r["runs"]] + [""] * (3 - len(r["runs"]))
        lines.append(f"| {r['metric']} | {r['requirement']} | " + " | ".join(cells)
                     + f" | **{r['median']:,.2f} {r['unit']}** | {op} {r['limit']:,} {r['unit']} | "
                     + ("PASS" if r["passed"] else "FAIL") + " |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    runs = load(args.directory, "api-load-run*.json")
    rows = (api_rows(runs) if runs else []) + single_rows(args.directory)
    concurrency = load(args.directory, "checkout-verify-run*.json")
    args.output.write_text(json.dumps({"rows": rows, "checkout_concurrency": concurrency}, indent=1),
                           encoding="utf-8")
    sys.stdout.write(table(rows) + "\n")
    for run in concurrency:
        failed = [k for k, ok in run["checks"].items() if not ok]
        sys.stdout.write(f"\ncheckout concurrency product {run['product_id']}: "
                         f"{'PASS' if run['passed'] else 'FAIL ' + ', '.join(failed)}\n")
    return 0 if all(r["passed"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
