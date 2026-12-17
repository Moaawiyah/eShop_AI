#!/usr/bin/env python3
"""Security scan policy helpers (SHOP-079; policy: docs/SECURITY.md section 15).

Subcommands (standard library only):
  check                Validate security/exceptions.toml; fail on an invalid or expired entry.
  ids SCANNER          Print the active exception ids for a scanner, one per line.
  trivy-ignore         Print the active Trivy exceptions as a Trivy ignore file (JSON is valid YAML);
                       Trivy itself also enforces `expired_at`.
  npm-audit            Read `npm audit --json` on stdin; fail on high or critical findings
                       that have no active exception.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "security" / "exceptions.toml"
SCANNERS = frozenset({"npm-audit", "pip-audit", "trivy"})
MAX_LIFETIME = timedelta(days=90)
BLOCKING_NPM = frozenset({"high", "critical"})
MIN_JUSTIFICATION = 20


@dataclass(frozen=True)
class Waiver:
    id: str
    scanner: str
    expires: date
    kind: str = "vulnerability"  # Trivy only: "vulnerability" or "secret"
    paths: tuple[str, ...] = ()  # Trivy secrets: glob(s) the exception is limited to
    justification: str = ""


def load(path: Path, today: date) -> tuple[list[Waiver], list[str]]:
    """Return (exceptions that are valid and active, human-readable errors)."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    active: list[Waiver] = []
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(data.get("exceptions", []), start=1):
        label = f"exception #{index} ({entry.get('id', '?')})"
        missing = [k for k in ("id", "scanner", "justification", "owner", "expires")
                   if not str(entry.get(k, "")).strip()]
        if missing:
            errors.append(f"{label}: missing {', '.join(missing)}")
            continue
        expires = entry["expires"]
        if not isinstance(expires, date):
            errors.append(f"{label}: expires must be a TOML date (YYYY-MM-DD)")
        elif expires < today:
            errors.append(f"{label}: expired on {expires}; fix the finding or renew through review")
        elif expires - today > MAX_LIFETIME:
            errors.append(f"{label}: expires {expires}, more than {MAX_LIFETIME.days} days away")
        if entry["scanner"] not in SCANNERS:
            errors.append(f"{label}: scanner must be one of {sorted(SCANNERS)}")
        if len(entry["justification"].strip()) < MIN_JUSTIFICATION:
            errors.append(f"{label}: justification is too short to be reviewable")
        key = (entry["scanner"], entry["id"])
        if key in seen:
            errors.append(f"{label}: duplicate for scanner {entry['scanner']}")
        seen.add(key)
        if isinstance(expires, date) and expires >= today and entry["scanner"] in SCANNERS:
            kind = entry.get("kind", "vulnerability")
            paths = tuple(entry.get("paths", ()))
            if kind not in {"vulnerability", "secret"}:
                errors.append(f"{label}: kind must be vulnerability or secret")
            if kind == "secret" and not paths:
                errors.append(f"{label}: a secret exception must be limited to paths")
            active.append(Waiver(entry["id"], entry["scanner"], expires, kind, paths, entry["justification"].strip()))
    return active, errors


def advisory_ids(vulnerability: Mapping[str, object]) -> set[str]:
    """Blocking advisory ids of an npm audit entry (origin entries only; strings are transitive)."""
    blocking: set[str] = set()
    for via in vulnerability.get("via", []):  # type: ignore[attr-defined]
        if isinstance(via, dict) and via.get("severity") in BLOCKING_NPM:
            blocking.add(str(via.get("url", "")).rsplit("/", 1)[-1] or str(via.get("source")))
    return blocking


def npm_gate(report: Mapping[str, object], waived: Iterable[str]) -> tuple[list[str], dict[str, int]]:
    """Return (blocking finding descriptions, counts per severity)."""
    waived_ids = set(waived)
    vulnerabilities: Mapping[str, Mapping[str, object]] = report.get("vulnerabilities", {})  # type: ignore[assignment]
    counts: dict[str, int] = {}
    blocking: list[str] = []
    for name, vuln in sorted(vulnerabilities.items()):
        severity = str(vuln.get("severity", "unknown"))
        counts[severity] = counts.get(severity, 0) + 1
        if severity not in BLOCKING_NPM:
            continue
        ids = advisory_ids(vuln)
        if ids and ids <= waived_ids:
            continue
        blocking.append(f"{name}: {severity} ({', '.join(sorted(ids)) or 'transitive'})")
    return blocking, counts


def trivy_ignore(active: Iterable[Waiver]) -> dict[str, list[dict[str, object]]]:
    """Trivy ignore-file content for the active Trivy exceptions."""
    result: dict[str, list[dict[str, object]]] = {"vulnerabilities": [], "secrets": []}
    for w in active:
        if w.scanner != "trivy":
            continue
        item: dict[str, object] = {"id": w.id, "statement": w.justification, "expired_at": f"{w.expires.isoformat()}T23:59:59Z"}
        if w.kind == "secret":
            item["paths"] = list(w.paths)
            result["secrets"].append(item)
        else:
            result["vulnerabilities"].append(item)
    return result


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sub.add_parser("npm-audit")
    sub.add_parser("trivy-ignore")
    ids = sub.add_parser("ids")
    ids.add_argument("scanner", choices=sorted(SCANNERS))
    args = parser.parse_args(argv)

    active, errors = load(args.file, today or date.today())
    if errors:
        for error in errors:
            print(f"::error::{error}")
        return 1
    if args.command == "check":
        print(f"{len(active)} active security exception(s); all valid.")
        return 0
    if args.command == "trivy-ignore":
        print(json.dumps(trivy_ignore(active), indent=2))
        return 0
    if args.command == "ids":
        print("\n".join(sorted(e.id for e in active if e.scanner == args.scanner)))
        return 0
    report = json.load(sys.stdin)
    if "vulnerabilities" not in report:  # e.g. {"error": ...}: the audit did not run
        print("::error::npm audit produced no vulnerability report (registry or lockfile error).")
        return 1
    blocking, counts = npm_gate(report, (e.id for e in active if e.scanner == "npm-audit"))
    print(f"npm audit severities: {counts or 'none'}")
    for finding in blocking:
        print(f"::error::blocking npm finding {finding}")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
