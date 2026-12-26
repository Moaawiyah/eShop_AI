"""Reads the gate files of scripts/trivy_scan.sh for scripts/cluster.sh images (SHOP-085).

python3 -m cluster_proofs.scan DIR     number of findings per gate; fails when the scan did not finish
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

GATES = ("critical", "high")


def findings(folder: Path, gate: str) -> set[str]:
    """Raises when the file is missing or broken: an unfinished scan is never a pass."""
    results = json.loads((folder / f"gate-{gate}.json").read_text(encoding="utf-8")).get("Results") or []
    found = {f"{v['VulnerabilityID']} {v['PkgName']}" for r in results for v in r.get("Vulnerabilities") or []}
    return found | {f"secret:{s['RuleID']}" for r in results for s in r.get("Secrets") or []}


def main(args: list[str]) -> int:
    print(", ".join(f"{len(findings(Path(args[0]), gate))} {gate}" for gate in GATES))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
