#!/usr/bin/env python3
"""Fail CI on unexpected skipped tests (SHOP-078). Standard library only.

    check_skips.py playwright --allowlist tests/e2e/skip-allowlist.json REPORT.json [REPORT.json ...]
    check_skips.py junit REPORT.xml [REPORT.xml ...]
    check_skips.py unittest LOG.txt

- playwright: a skipped test must be listed in the allowlist (project and title). An allowlist entry
  whose test ran in this report without being skipped is STALE and fails: a stale entry would silently
  pre-approve a future skip. Entries whose test is not in the report (another shard or project) are
  ignored here; scripts/tests/test_check_skips.py checks that every title still exists in the specs.
  Flaky tests (passed on retry) are reported as warnings and in the job summary, never as failures.
- junit: any skip fails, except strict xfail (`pytest.xfail`), which is the tests/ai mechanism for
  known defects (a strict xfail that passes is a failure of pytest itself).
- unittest: any skip in a verbose unittest log fails (CI has every tool the tests need).
A gate that saw nothing run proves nothing: a junit or playwright report without any test, playwright
reports in which every test was skipped and a unittest log with "Ran 0 tests" are unusable input.
Exit codes: 0 ok, 1 findings, 2 unusable input.
"""

from __future__ import annotations

import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

Key = tuple[str, str]  # (project, title)


def summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def load_allowlist(path: Path) -> dict[Key, str]:
    entries = json.loads(path.read_text(encoding="utf-8"))["skips"]
    allowed: dict[Key, str] = {}
    for entry in entries:
        if not entry.get("reason", "").strip():
            raise ValueError(f"allowlist entry without a reason: {entry}")
        allowed[(entry["project"], entry["title"])] = entry["reason"]
    return allowed


def collect(node: dict[str, Any], found: dict[str, dict[Key, list[str]]], file: str = "") -> None:
    file = node.get("file", file)
    for spec in node.get("specs", []):
        for test in spec.get("tests", []):
            key = (test.get("projectName", ""), spec["title"])
            found.setdefault(test["status"], {}).setdefault(key, []).append(spec.get("file", file))
    for child in node.get("suites", []):
        collect(child, found, file)


class NoTests(ValueError):
    """A report without tests."""


def check_playwright(allowlist: Path, reports: list[Path]) -> int:
    allowed = load_allowlist(allowlist)
    found: dict[str, dict[Key, list[str]]] = {}
    for report in reports:
        own: dict[str, dict[Key, list[str]]] = {}
        collect(json.loads(report.read_text(encoding="utf-8")), own)
        if not own:
            raise NoTests(f"no tests in {report}")
        for status, tests in own.items():
            for key, files in tests.items():
                found.setdefault(status, {}).setdefault(key, []).extend(files)
    skipped, flaky = found.get("skipped", {}), found.get("flaky", {})
    ran = {key for status, tests in found.items() if status != "skipped" for key in tests}
    problems: list[str] = []
    for (project, title), files in sorted(skipped.items()):
        if (project, title) not in allowed:
            problems.append(f"unexpected skip [{project}] {title} ({files[0]})")
    for (project, title) in sorted(allowed):
        if (project, title) in ran and (project, title) not in skipped:
            problems.append(f"stale allowlist entry [{project}] {title}: the test ran, remove the entry")
    lines = [f"Playwright skips: {sum(map(len, skipped.values()))} (allowlisted: "
             f"{sum(1 for k in skipped if k in allowed)}), flaky: {len(flaky)}"]
    for (project, title) in sorted(flaky):
        lines.append(f"::warning::flaky (passed on retry) [{project}] {title}")
    lines += [f"::error::{p}" for p in problems]
    print("\n".join(lines))
    md = ["### Playwright skips and flaky tests", "",
          f"Skipped: {sum(map(len, skipped.values()))}, unexpected: "
          f"{sum(1 for p in problems if p.startswith('unexpected'))}, flaky: {len(flaky)}"]
    md += [f"- flaky (passed on retry): `{p}` {t}" for p, t in sorted(flaky)]
    md += [f"- FAILED: {p}" for p in problems]
    summary(md)
    if not ran and not problems:
        raise NoTests("no tests ran: every test in the reports was skipped")
    return 1 if problems else 0


def check_junit(reports: list[Path]) -> int:
    skips: list[str] = []
    xfails = total = 0
    for report in reports:
        cases = list(ET.parse(report).getroot().iter("testcase"))
        if not cases:
            raise NoTests(f"no tests in {report}")
        for case in cases:
            total += 1
            for skipped in case.findall("skipped"):
                name = f"{case.get('classname')}::{case.get('name')}"
                if skipped.get("type") == "pytest.xfail":
                    xfails += 1
                else:
                    skips.append(f"{name}: {skipped.get('message', '')}")
    print(f"tests={total} skipped={len(skips)} strict-xfail={xfails}")
    for skip in skips:
        print(f"::error::unexpected skip {skip}")
    summary([f"### Skips: {len(skips)} unexpected of {total} tests ({xfails} strict xfail)"])
    return 1 if skips else 0


def check_unittest(log: Path) -> int:
    text = log.read_text(encoding="utf-8")
    skips = re.findall(r"^(.*) \.\.\. skipped (.*)$", text, flags=re.MULTILINE)
    # The runner's own result line, the last one: tests print "skipped=..." lines of their own.
    results = re.findall(r"^(?:OK|FAILED|NO TESTS RAN)(?: \(([^)]*)\))?$", text, flags=re.MULTILINE)
    counted = re.search(r"skipped=(\d+)", results[-1]) if results else None
    ran = re.findall(r"^Ran (\d+) tests?", text, flags=re.MULTILINE)
    if not ran or not results:
        print("::error::no unittest result found in the log")
        return 2
    if int(ran[-1]) == 0:
        raise NoTests(f"no tests in {log}")
    count = max(len(skips), int(counted.group(1)) if counted else 0)
    print(f"unittest skipped={count}")
    for name, reason in skips:
        print(f"::error::unexpected skip {name}: {reason}")
    if count and not skips:
        print("::error::skips reported without detail; run unittest with -v")
    summary([f"### Script tests: {count} skipped"])
    return 1 if count else 0


def main(argv: list[str]) -> int:
    try:
        if len(argv) > 4 and argv[1] == "playwright" and argv[2] == "--allowlist":
            return check_playwright(Path(argv[3]), [Path(a) for a in argv[4:]])
        if len(argv) > 2 and argv[1] == "junit":
            return check_junit([Path(a) for a in argv[2:]])
        if len(argv) == 3 and argv[1] == "unittest":
            return check_unittest(Path(argv[2]))
    except NoTests as error:
        print(f"::error::{error}")
        return 2
    except (OSError, ValueError, KeyError, json.JSONDecodeError, ET.ParseError) as error:
        print(f"::error::cannot read the test report: {error}")
        return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
