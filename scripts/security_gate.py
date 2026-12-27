#!/usr/bin/env python3
"""Security scan policy helpers (SHOP-079; policy: docs/SECURITY.md section 15).

Subcommands (standard library only):
  check                Validate security/exceptions.toml; fail on an invalid or expired entry.
  ids SCANNER          Print the active exception ids for a scanner, one per line.
  trivy-ignore [--config]
                       Print the active Trivy exceptions as a Trivy ignore file (JSON is valid YAML);
                       Trivy itself also enforces `expired_at`. Exceptions for misconfigurations are
                       left out unless --config is given (the config scan of scripts/trivy_scan.sh).
  npm-audit            Read `npm audit --json` on stdin; fail on high or critical findings
                       unless every advisory they come from has an active exception.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "security" / "exceptions.toml"
SCANNERS = frozenset({"npm-audit", "pip-audit", "trivy"})
MAX_LIFETIME = timedelta(days=90)
REPORTED_NPM = frozenset({"info", "low", "moderate"})  # everything else blocks, also an unknown severity
MIN_JUSTIFICATION = 20
KINDS = ("vulnerability", "secret", "misconfiguration")
MISCONFIGURATION_ID = re.compile(r"[A-Z]{2,}(-[A-Z]+)*-\d{4}")
EXACT_FILE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*(/[A-Za-z0-9_-][A-Za-z0-9._-]*)*")  # no wildcard, no `..`, not absolute


@dataclass(frozen=True)
class Waiver:
    id: str
    scanner: str
    expires: date
    kind: str = "vulnerability"  # Trivy only: one of KINDS
    paths: tuple[str, ...] = ()  # secret: glob(s); misconfiguration: exactly one file
    justification: str = ""


def misconfiguration_errors(entry: Mapping[str, object]) -> list[str]:
    """A waived misconfiguration is one rule in one file of this repository, and only for the Trivy config scan."""
    paths = entry.get("paths")
    exact = isinstance(paths, list) and len(paths) == 1 and isinstance(paths[0], str) and EXACT_FILE.fullmatch(paths[0])
    checks = {
        "a misconfiguration exception is only for scanner trivy": entry["scanner"] == "trivy",
        "a misconfiguration exception needs the exact id of one rule": bool(MISCONFIGURATION_ID.fullmatch(str(entry["id"]))),
        "a misconfiguration exception needs exactly one file path, without wildcards": bool(exact),
    }
    return [text for text, passed in checks.items() if not passed]


def load(path: Path, today: date) -> tuple[list[Waiver], list[str]]:
    """Return (exceptions that are valid and active, human-readable errors)."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    active: list[Waiver] = []
    seen: set[tuple[str, ...]] = set()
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
        key: tuple[str, ...] = (entry["scanner"], entry["id"])
        if entry.get("kind") == "misconfiguration":  # one entry covers one file, so another file needs its own
            key += (str(entry.get("paths")),)
        if key in seen:
            errors.append(f"{label}: duplicate for scanner {entry['scanner']}")
        seen.add(key)
        if isinstance(expires, date) and expires >= today and entry["scanner"] in SCANNERS:
            kind = entry.get("kind", "vulnerability")
            paths = tuple(entry.get("paths", ()))
            if kind not in KINDS:
                errors.append(f"{label}: kind must be one of {', '.join(KINDS)}")
            if kind == "misconfiguration":
                errors += [f"{label}: {text}" for text in misconfiguration_errors(entry)]
            if kind == "secret" and not paths:
                errors.append(f"{label}: a secret exception must be limited to paths")
            active.append(Waiver(entry["id"], entry["scanner"], expires, kind, paths, entry["justification"].strip()))
    return active, errors


def blocking_origins(name: str, vulnerabilities: Mapping[str, Mapping[str, object]]) -> tuple[set[str], set[str]]:
    """Follow the `via` chain of a package; return (blocking advisory ids, links that lead nowhere).

    A `via` entry is an advisory (object) or the name of another affected package (string).
    An advisory without a known non-blocking severity counts as blocking.
    """
    advisories: set[str] = set()
    unresolved: set[str] = set()
    seen: set[str] = set()
    queue = [name]
    while queue:
        package = queue.pop()
        if package in seen:
            continue
        seen.add(package)
        via = vulnerabilities.get(package, {}).get("via")
        if not isinstance(via, list) or not via:
            unresolved.add(package)
            continue
        for link in via:
            if isinstance(link, str):
                queue.append(link)
            elif not isinstance(link, dict):
                unresolved.add(package)
            elif link.get("severity") not in REPORTED_NPM:
                advisory = str(link.get("url") or "").rsplit("/", 1)[-1]
                if advisory:
                    advisories.add(advisory)
                else:  # nothing an exception could name
                    unresolved.add(package)
    return advisories, unresolved


def npm_gate(report: Mapping[str, object], waived: Iterable[str]) -> tuple[list[str], dict[str, int]]:
    """Return (blocking finding descriptions, counts per severity).

    A high or critical package passes only when its whole chain resolves and every blocking
    advisory in it is waived.
    """
    waived_ids = set(waived)
    vulnerabilities: Mapping[str, Mapping[str, object]] = report.get("vulnerabilities", {})  # type: ignore[assignment]
    counts: dict[str, int] = {}
    blocking: list[str] = []
    for name, vuln in sorted(vulnerabilities.items()):
        severity = str(vuln.get("severity", "unknown"))
        counts[severity] = counts.get(severity, 0) + 1
        if severity in REPORTED_NPM:
            continue
        ids, unresolved = blocking_origins(name, vulnerabilities)
        if ids and not unresolved and ids <= waived_ids:
            continue
        reasons = sorted(ids - waived_ids) + [f"unresolved chain at {link}" for link in sorted(unresolved)]
        blocking.append(f"{name}: {severity} ({', '.join(reasons) or 'no advisory found'})")
    return blocking, counts


def trivy_ignore(active: Iterable[Waiver], *, config: bool = False) -> dict[str, list[dict[str, object]]]:
    """Trivy ignore-file content for the active Trivy exceptions; misconfigurations only for the config scan."""
    result: dict[str, list[dict[str, object]]] = {"vulnerabilities": [], "secrets": []}
    if config:
        result["misconfigurations"] = []
    for w in active:
        if w.scanner != "trivy":
            continue
        item: dict[str, object] = {"id": w.id, "statement": w.justification, "expired_at": f"{w.expires.isoformat()}T23:59:59Z"}
        if w.kind == "misconfiguration":
            if config:
                result["misconfigurations"].append(item | {"paths": list(w.paths)})
        elif w.kind == "secret":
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
    sub.add_parser("trivy-ignore").add_argument("--config", action="store_true")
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
        print(json.dumps(trivy_ignore(active, config=args.config), indent=2))
        return 0
    if args.command == "ids":
        print("\n".join(sorted(e.id for e in active if e.scanner == args.scanner)))
        return 0
    report = json.load(sys.stdin)
    if "error" in report or "vulnerabilities" not in report:  # the audit did not run
        print("::error::npm audit produced no vulnerability report (registry or lockfile error).")
        return 1
    blocking, counts = npm_gate(report, (e.id for e in active if e.scanner == "npm-audit"))
    print(f"npm audit severities: {counts or 'none'}")
    for finding in blocking:
        print(f"::error::blocking npm finding {finding}")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
