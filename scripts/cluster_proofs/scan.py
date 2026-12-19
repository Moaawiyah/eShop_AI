"""Reads the gate files of scripts/trivy_scan.sh for scripts/cluster.sh images (SHOP-085).

python3 -m cluster_proofs.scan verdict DIR KNOWN   exit 0 only if KNOWN is the one and only finding
python3 -m cluster_proofs.scan count DIR           number of findings with a fix, for images the project doesn't build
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


def only_known(folder: Path, known: str) -> tuple[bool, str]:
    found = {item.split()[0] for gate in GATES for item in findings(folder, gate)}
    if not found:
        return False, "the scan failed without a finding"
    return found == {known}, " ".join(sorted(found - {known}))


def main(args: list[str]) -> int:
    if args[0] == "verdict":
        accepted, reason = only_known(Path(args[1]), args[2])
        print(reason)
        return 0 if accepted else 1
    print(", ".join(f"{len(findings(Path(args[1]), gate))} {gate}" for gate in GATES))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
