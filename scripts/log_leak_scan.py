#!/usr/bin/env python3
"""Log leakage scan (SHOP-082; AC-036, NFR-SEC-014, NFR-PRIV-002). Standard library only.

Scans log files for (1) exact secret values (canaries and values captured at run time by the
test suites) and (2) generic patterns: sensitive key names followed by an unredacted value,
bearer tokens, session cookies, private keys and 32+ character tokens next to sensitive key
names. Optionally runs Gitleaks over the same files.

A finding shows the file, the line number, the detector and the length of the match. The
secret itself is never printed or written to the report. Missing evidence is a failure, never a
pass: nothing to scan, an `--expect`ed source that is absent or blank, or no usable secret value
to search for in any one secrets file. Exit status: 0 = clean, 1 = findings, 2 = usage, input or missing evidence.

    python3 scripts/log_leak_scan.py --secrets-file secrets.txt --expect app.log LOG_DIR...

A secrets file holds one value per line, either `value` or `label<TAB>value`. Values shorter
than `--min-length` (default 8) or with fewer than 4 distinct characters are skipped and counted,
because they would match ordinary log text.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from log_leak_frames import FRAME_LOGS, Frames
from log_leak_test_names import RUNNER_LOGS, generic_views

PLACEHOLDERS = frozenset(
    {"[redacted]", "redacted", "null", "none", "true", "false", "***", "[email]"}
)
# How Pydantic prints any non-empty secret; text that is glued to it is not part of the mask.
MASKED = re.compile(r"""SecretStr\('\*{10}'\)(?=[\s,)\]}"']|$)""")
_KEY = (
    r"[\w.-]*(?:password|passwd|secret|token|session|csrf|api[_-]?key|authorization|cookie|credential)"
    r"[\w.-]*"
)
# `"key": "value"`, `key=value`, `Key: value` (the value is checked separately).
KEY_VALUE = re.compile(rf"(?P<key>{_KEY})[\"']?\s*[:=]\s*[\"']?(?P<value>[^\s\"',;}}]+)", re.I)
BEARER = re.compile(r"\b(?:bearer|basic)\s+(?P<value>[A-Za-z0-9._~+/=-]{8,})", re.I)
SESSION_COOKIE = re.compile(
    r"\b(?:__Host-|__Secure-)?eshop_session\w*=(?P<value>[A-Za-z0-9_-]{16,})"
)
TOKEN_NEAR_KEY = re.compile(
    rf"{_KEY}[\"']?\W{{0,6}}(?P<value>[A-Fa-f0-9]{{32,}}|[A-Za-z0-9_-]{{32,}})", re.I
)
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
MIN_DISTINCT_CHARS = 4  # `aaaaaaaa` is a placeholder, not a secret; it would match ordinary text
MIN_VALUE_LENGTH = 6  # shorter values after a sensitive key (`token_count=5`) are not secrets


@dataclass(frozen=True, slots=True)
class Finding:
    file: str
    line: int
    detector: str
    label: str
    length: int  # length of the matched value; the value itself is never kept


def load_secrets(paths: Iterable[Path], min_length: int) -> tuple[dict[str, str], int]:
    """Map value -> label from the secrets files, plus the number of too-short values."""
    secrets: dict[str, str] = {}
    skipped = 0
    for path in paths:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            label, _, value = raw.rpartition("\t")
            value = value.strip()
            if not value:
                continue
            if len(value) < min_length or len(set(value)) < MIN_DISTINCT_CHARS:
                skipped += 1
                continue
            secrets.setdefault(value, label or "secret")
    return secrets, skipped


def _variants(value: str) -> set[str]:
    """The value as it may appear in JSON output (escaped) or in a URL."""
    return {
        value,
        json.dumps(value)[1:-1],
        urllib.parse.quote(value, safe=""),
        urllib.parse.quote_plus(value),
    }


def _is_placeholder(value: str) -> bool:
    lowered = value.strip("\"'").lower()
    return lowered in PLACEHOLDERS or lowered.isdigit() or len(lowered) < MIN_VALUE_LENGTH


def scan_line(
    line: str, needles: dict[str, tuple[str, str]], runner: bool = False, source: bool = False
) -> Iterator[tuple[str, str, int]]:
    """Yield `(detector, label, matched length)` for one line; `runner`: test runner output,
    `source`: a line of source that the runner printed (values are still searched for)."""
    for needle, (label, original) in needles.items():
        if needle in line:
            yield "secret", label, len(original)
    if source:
        return
    for view in generic_views(line) if runner else [line]:
        yield from _scan_patterns(view)


def _scan_patterns(line: str) -> Iterator[tuple[str, str, int]]:
    for match in KEY_VALUE.finditer(line):
        masked = MASKED.match(line, match.start("value"))
        if not masked and not _is_placeholder(match["value"]):
            yield "sensitive-key-value", match["key"].lower(), len(match["value"])
    for match in BEARER.finditer(line):
        if match["value"].lower() not in PLACEHOLDERS:
            yield "bearer-token", "authorization", len(match["value"])
    for match in SESSION_COOKIE.finditer(line):
        yield "session-cookie", "eshop_session", len(match["value"])
    for match in TOKEN_NEAR_KEY.finditer(line):
        yield "long-token-near-key", "token", len(match["value"])
    if PRIVATE_KEY.search(line):
        yield "private-key", "private_key", 0


def scan_file(
    path: Path, needles: dict[str, tuple[str, str]], name: str
) -> tuple[int, list[Finding]]:
    findings: set[Finding] = set()
    count = 0
    frames = Frames() if path.name in FRAME_LOGS else None
    with path.open(encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            count += 1
            runner = path.name in RUNNER_LOGS
            source = frames is not None and frames.is_source(line)
            hits = scan_line(line, needles, runner, source)
            findings.update(Finding(name, number, *hit) for hit in hits)
    return count, sorted(findings, key=lambda f: (f.line, f.detector, f.label))


def log_files(inputs: Iterable[Path]) -> Iterator[Path]:
    for entry in inputs:
        if entry.is_dir():
            yield from sorted(p for p in entry.rglob("*") if p.is_file())
        elif entry.is_file():
            yield entry
        else:
            raise FileNotFoundError(entry.name)


def missing_evidence(
    inputs: list[Path], files: list[Path], expected: list[str], empty_secrets: list[str]
) -> list[str]:
    """Why a clean result would prove nothing. `expected` names are relative to a log directory."""
    problems = [f"no secret values were recorded in {name}" for name in empty_secrets]
    if not any(_has_text(path) for path in files):
        problems.append("there is no log text to scan")
    for name in expected:
        if not any(_has_text(root / name) for root in inputs):
            problems.append(f"expected source is missing or empty: {name}")
    return problems


def _has_text(path: Path) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as handle:
        return any(line.replace(b"\0", b"").strip() for line in handle)  # NUL bytes are not text


def run_gitleaks(binary: str, directory: Path, config: Path | None) -> list[Finding]:
    """Gitleaks over a directory of log files; its report is read, never its secrets."""
    with tempfile.TemporaryDirectory() as workdir:
        report = Path(workdir) / "gitleaks.json"
        command = [binary, "dir", str(directory), "--redact", "--no-banner", "--exit-code", "0"]
        command += ["--report-format", "json", "--report-path", str(report)]
        if config:
            command += ["--config", str(config)]
        subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603
        entries = json.loads(report.read_text()) if report.exists() else []
    return [
        Finding(
            Path(e["File"]).name,
            int(e["StartLine"]),
            "gitleaks",
            e["RuleID"],
            len(e.get("Secret", "")),
        )
        for e in entries
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("logs", nargs="+", type=Path, help="log files or directories")
    parser.add_argument("--secrets-file", action="append", default=[], type=Path)
    parser.add_argument(
        "--expect",
        action="append",
        default=[],
        metavar="NAME",
        help="a log file, relative to a log directory, that must exist and not be blank",
    )
    parser.add_argument("--min-length", type=int, default=8)
    parser.add_argument("--report", type=Path, help="write the masked JSON report here")
    parser.add_argument("--gitleaks", help="path of a gitleaks binary to run as well")
    parser.add_argument("--gitleaks-config", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        secrets, skipped = load_secrets(args.secrets_file, args.min_length)
        empty = [p.name for p in args.secrets_file if not load_secrets([p], args.min_length)[0]]
        files = list(log_files(args.logs))
    except (OSError, UnicodeError) as error:
        print(f"log_leak_scan: cannot read input: {type(error).__name__}", file=sys.stderr)
        return 2
    needles = {
        variant: (label, value) for value, label in secrets.items() for variant in _variants(value)
    }
    findings: list[Finding] = []
    lines: dict[str, int] = {}
    for path in files:
        key = f"{path.parent.name}/{path.name}"
        lines[key], found = scan_file(path, needles, key)
        findings += found
    if args.gitleaks:
        binary = shutil.which(args.gitleaks) or args.gitleaks
        for root in {p for p in args.logs if p.is_dir()} or {p.parent for p in args.logs}:
            findings += run_gitleaks(binary, root, args.gitleaks_config)
    empty = empty if args.secrets_file else ["any secrets file (none was given)"]
    missing = missing_evidence(args.logs, files, args.expect, empty)
    summary = {
        "expected_sources": args.expect,
        "missing_evidence": missing,
        "files": len(files),
        "lines_scanned": sum(lines.values()),
        "lines_per_file": lines,
        "secrets_checked": len(secrets),
        "secrets_skipped_too_short": skipped,
        "gitleaks": bool(args.gitleaks),
        "findings": [asdict(f) for f in findings],
    }
    if args.report:
        args.report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(
        f"log_leak_scan: {summary['files']} files, {summary['lines_scanned']} lines, "
        f"{len(secrets)} secret values ({skipped} too short), {len(findings)} findings"
    )
    for f in findings:
        print(f"  {f.file}:{f.line}: {f.detector} [{f.label}] (masked, {f.length} chars)")
    for problem in missing:
        print(f"log_leak_scan: {problem}", file=sys.stderr)
    if findings:
        return 1
    return 2 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
