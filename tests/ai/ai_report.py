"""Collects per-case outcomes and measurements, and writes the JSON report (CI artifact).

The report goes to `$AI_EVAL_REPORT` when set, else `tests/ai/report/ai_eval_report.json`
(git-ignored). Writing never fails a test run; the assertions do that.
"""

from __future__ import annotations

import json
import math
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_REPORT = Path(__file__).parent / "report" / "ai_eval_report.json"
P95_LIMIT_SECONDS = 1.0  # NFR-PERF-007


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile (no interpolation): the value at rank ceil(p * n)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)] if ordered else 0.0


@dataclass
class Report:
    versions: dict[str, str] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)
    counters: Counter[str] = field(default_factory=Counter)
    latencies: list[float] = field(default_factory=list)
    environment: dict[str, Any] = field(default_factory=dict)

    def add_case(self, suite: str, case_id: str, violations: dict[str, list[str]]) -> None:
        failed = {name: v for name, v in violations.items() if v}
        self.cases.append(
            {"suite": suite, "id": case_id, "passed": not failed, "violations": failed}
        )

    def count(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def latency_stats(self) -> dict[str, Any]:
        values = self.latencies
        return {
            "samples": len(values),
            "p50_ms": round(percentile(values, 0.50) * 1000, 2),
            "p95_ms": round(percentile(values, 0.95) * 1000, 2),
            "max_ms": round(max(values, default=0.0) * 1000, 2),
            "limit_p95_ms": P95_LIMIT_SECONDS * 1000,
        }

    def suites(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for case in self.cases:
            suite = out.setdefault(case["suite"], {"total": 0, "passed": 0, "failed_ids": []})
            suite["total"] += 1
            suite["passed"] += case["passed"]
            if not case["passed"]:
                suite["failed_ids"].append(case["id"])
        for suite in out.values():
            suite["pass_rate"] = round(suite["passed"] / suite["total"], 4)
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "dataset_versions": self.versions,
            "environment": self.environment,
            "suites": self.suites(),
            "measurements": dict(self.counters),
            "latency": self.latency_stats(),
            "cases": self.cases,
        }

    def write(self) -> Path:
        path = Path(os.environ.get("AI_EVAL_REPORT") or DEFAULT_REPORT)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.as_dict(), indent=2, sort_keys=True) + "\n")
        return path


REPORT = Report()
