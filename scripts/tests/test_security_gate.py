"""Policy tests for scripts/security_gate.py (SHOP-079): exceptions expire, npm audit gate."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("security_gate", REPO / "scripts" / "security_gate.py")
assert _spec and _spec.loader
gate = importlib.util.module_from_spec(_spec)
sys.modules["security_gate"] = gate
_spec.loader.exec_module(gate)

TODAY = date(2026, 12, 17)
VALID = """
[[exceptions]]
id = "GHSA-aaaa-bbbb-cccc"
scanner = "npm-audit"
justification = "Dev-only tool, not reachable from the running application."
owner = "owner"
expires = {expires}
"""


def write(text: str) -> Path:
    handle = tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False, encoding="utf-8")
    handle.write(text)
    handle.close()
    return Path(handle.name)


def run(args: list[str], stdin: str = "") -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out):
        code = gate.main(args, today=TODAY)
    return code, out.getvalue()


def npm_report(severity: str, advisory: str = "GHSA-aaaa-bbbb-cccc") -> str:
    via = [{"source": 1, "name": "pkg", "severity": severity, "url": f"https://github.com/advisories/{advisory}"}]
    return json.dumps({"vulnerabilities": {"pkg": {"severity": severity, "via": via}}})


class ExceptionPolicyTests(unittest.TestCase):
    def check(self, text: str) -> tuple[int, str]:
        return run(["--file", str(write(text)), "check"])

    def test_repository_exceptions_file_is_valid(self) -> None:
        self.assertEqual(run(["check"])[0], 0)

    def test_active_exception_passes(self) -> None:
        self.assertEqual(self.check(VALID.format(expires="2027-01-31"))[0], 0)

    def test_expired_exception_fails(self) -> None:
        code, out = self.check(VALID.format(expires="2026-12-16"))
        self.assertEqual(code, 1)
        self.assertIn("expired", out)

    def test_expiry_too_far_away_fails(self) -> None:
        self.assertEqual(self.check(VALID.format(expires="2027-12-31"))[0], 1)

    def test_missing_owner_fails(self) -> None:
        self.assertEqual(self.check(VALID.format(expires="2027-01-31").replace('owner = "owner"', ""))[0], 1)

    def test_unknown_scanner_and_short_justification_fail(self) -> None:
        text = VALID.format(expires="2027-01-31").replace("npm-audit", "other").replace(
            "Dev-only tool, not reachable from the running application.", "ok"
        )
        code, out = self.check(text)
        self.assertEqual(code, 1)
        self.assertIn("scanner must be", out)
        self.assertIn("justification", out)

    def test_ids_lists_only_active_entries_for_the_scanner(self) -> None:
        path = write(VALID.format(expires="2027-01-31"))
        self.assertEqual(run(["--file", str(path), "ids", "npm-audit"])[1].strip(), "GHSA-aaaa-bbbb-cccc")
        self.assertEqual(run(["--file", str(path), "ids", "pip-audit"])[1].strip(), "")


class MisconfigurationTests(unittest.TestCase):
    """The exception for Trivy KSV-0056 (owner's decision of 2026-12-27): one rule, one file, one scan, at most 90 days."""

    FILE = "deployment/argocd/install/access.yaml"

    def entry(self, *, expires: str = "2027-03-10", **changes: str) -> Path:
        fields = {"id": '"KSV-0056"', "scanner": '"trivy"', "kind": '"misconfiguration"', "paths": f'["{self.FILE}"]',
                  "justification": '"Needed for the local cluster only, checked elsewhere."', "owner": '"owner"'} | changes  # fmt: skip
        return write("[[exceptions]]\n" + "".join(f"{k} = {v}\n" for k, v in fields.items() if v) + f"expires = {expires}\n")

    def ignored(self, path: Path, *options: str) -> dict[str, list[dict[str, object]]]:
        code, out = run(["--file", str(path), "trivy-ignore", *options])
        self.assertEqual(code, 0, out)
        found: dict[str, list[dict[str, object]]] = json.loads(out)
        return found

    def test_it_reaches_only_the_config_scan(self) -> None:
        path = self.entry()
        [item] = self.ignored(path, "--config")["misconfigurations"]
        self.assertEqual((item["id"], item["paths"], item["expired_at"]), ("KSV-0056", [self.FILE], "2027-03-10T23:59:59Z"))
        self.assertEqual(self.ignored(path), {"vulnerabilities": [], "secrets": []})  # the image scan
        self.assertEqual([v for k, v in self.ignored(path, "--config").items() if k != "misconfigurations"], [[], []])
        for scanner in ("npm-audit", "pip-audit"):
            self.assertEqual(run(["--file", str(path), "ids", scanner])[1].strip(), "")

    def test_anything_wider_is_refused_by_every_command(self) -> None:
        wrong = [f'["{p}"]' for p in ("**", "*", "deployment/argocd/install/*.yaml", "deployment/**/access.yaml", "deployment/argocd/install/acces?.yaml",
                                      "deployment/argocd/install/{access,server-access}.yaml", "deployment/argocd/install/[a]ccess.yaml",
                                      "deployment/argocd/install/", "/deployment/argocd/install/access.yaml", "deployment/../access.yaml", "!x", "")]  # fmt: skip
        cases = [{"paths": p} for p in [*wrong, "", "[]", f'"{self.FILE}"', f'["{self.FILE}", "compose.yaml"]', "[7]"]]
        cases += [{"id": i} for i in ('"*"', '"KSV-*"', '"KSV"', '"KSV-0056,KSV-0041"')]
        cases += [{"scanner": s} for s in ('"pip-audit"', '"npm-audit"')]
        for change in cases:
            path = self.entry(**change)
            for command in (["check"], ["trivy-ignore", "--config"], ["ids", "pip-audit"]):
                with self.subTest(change=change, command=command):
                    code, out = run(["--file", str(path), *command])
                    self.assertEqual((code, "a misconfiguration exception" in out), (1, True), out)

    def test_expiry(self) -> None:
        for expires, expected in (("2026-12-16", "expired on"), ("2027-03-18", "more than 90 days")):
            for command in (["check"], ["trivy-ignore", "--config"]):
                code, out = run(["--file", str(self.entry(expires=expires)), *command])
                self.assertEqual((code, expected in out), (1, True), out)

    def test_every_file_needs_its_own_entry_and_has_only_one(self) -> None:
        first, second = self.entry().read_text(encoding="utf-8"), self.entry(paths='["compose.yaml"]').read_text(encoding="utf-8")
        both = write(first + "\n" + second)
        self.assertEqual([item["paths"] for item in self.ignored(both, "--config")["misconfigurations"]], [[self.FILE], ["compose.yaml"]])
        code, out = run(["--file", str(write(first + "\n" + first)), "check"])
        self.assertEqual((code, "duplicate for scanner trivy" in out), (1, True), out)
        for kind in ('"secret"', '"vulnerability"'):  # there the path does not make a second entry possible
            other = second.replace('"misconfiguration"', kind)
            code, out = run(["--file", str(write(first.replace('"misconfiguration"', kind) + "\n" + other)), "check"])
            self.assertEqual((code, "duplicate for scanner trivy" in out), (1, True), out)

    def test_an_unknown_kind_is_refused(self) -> None:
        self.assertEqual(run(["--file", str(self.entry(kind='"misconfig"')), "check"])[0], 1)

    def test_the_scan_asks_for_it_only_in_config_mode(self) -> None:
        script = (REPO / "scripts" / "trivy_scan.sh").read_text(encoding="utf-8")
        self.assertIn('[ "$mode" = image ] || ignore+=(--config)', script)
        self.assertEqual(script.count("--config)"), 1)


class NpmGateTests(unittest.TestCase):
    EMPTY = write("exceptions = []\n")

    def gate(self, report: str, file: Path | None = None) -> tuple[int, str]:
        return run(["--file", str(file or self.EMPTY), "npm-audit"], report)

    def test_audit_that_did_not_run_blocks(self) -> None:
        self.assertEqual(self.gate(json.dumps({"error": {"code": "ENOAUDIT"}}))[0], 1)
        self.assertEqual(self.gate(json.dumps({"error": {"code": "ENOAUDIT"}, "vulnerabilities": {}}))[0], 1)

    def test_high_blocks(self) -> None:
        self.assertEqual(self.gate(npm_report("high"))[0], 1)

    def test_critical_blocks(self) -> None:
        self.assertEqual(self.gate(npm_report("critical"))[0], 1)

    def test_moderate_and_low_do_not_block(self) -> None:
        self.assertEqual(self.gate(npm_report("moderate"))[0], 0)
        self.assertEqual(self.gate(npm_report("low"))[0], 0)

    def test_clean_report_passes(self) -> None:
        self.assertEqual(self.gate(json.dumps({"vulnerabilities": {}}))[0], 0)

    def test_active_exception_waives_the_advisory(self) -> None:
        path = write(VALID.format(expires="2027-01-31"))
        self.assertEqual(self.gate(npm_report("high"), path)[0], 0)
        self.assertEqual(self.gate(npm_report("high", "GHSA-zzzz-zzzz-zzzz"), path)[0], 1)

    def chain(self, *advisories: tuple[str, str], tail: object = None) -> str:
        """cli -> linkedom -> htmlparser2 -> domutils, where domutils carries the advisories."""
        origin: list[object] = [
            {"source": i, "severity": severity, "url": f"https://github.com/advisories/{ghsa}"}
            for i, (ghsa, severity) in enumerate(advisories)
        ]
        via: dict[str, object] = {"cli": ["linkedom"], "linkedom": ["htmlparser2"], "htmlparser2": ["domutils"],
                                  "domutils": origin if tail is None else tail}
        return json.dumps({"vulnerabilities": {n: {"severity": "high", "via": v} for n, v in via.items()}})

    def test_chain_passes_only_when_every_blocking_origin_is_waived(self) -> None:
        path = write(VALID.format(expires="2027-01-31"))
        waived, other = ("GHSA-aaaa-bbbb-cccc", "high"), ("GHSA-zzzz-zzzz-zzzz", "critical")
        self.assertEqual(self.gate(self.chain(waived), path)[0], 0)
        self.assertEqual(self.gate(self.chain(waived, ("GHSA-zzzz-zzzz-zzzz", "moderate")), path)[0], 0)
        self.assertEqual(self.gate(self.chain(waived))[0], 1)
        code, out = self.gate(self.chain(waived, other), path)
        self.assertEqual(code, 1)
        for name in ("cli", "linkedom", "htmlparser2", "domutils"):
            self.assertIn(f"{name}: high (GHSA-zzzz-zzzz-zzzz)", out)

    def test_chain_that_cannot_be_resolved_blocks(self) -> None:
        path = write(VALID.format(expires="2027-01-31"))
        known = {"source": 1, "severity": "high", "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}
        for tail in ([], [{"source": 1, "severity": "high"}], ["missing"], [known, "missing"], [known, 7], "domutils", ["cli"]):
            self.assertEqual(self.gate(self.chain(tail=tail), path)[0], 1, tail)
        without_severity = {"source": 9, "url": "https://github.com/advisories/GHSA-zzzz-zzzz-zzzz"}
        self.assertEqual(self.gate(self.chain(tail=[known, without_severity]), path)[0], 1)

    def test_cycle_with_a_waived_origin_ends(self) -> None:
        path = write(VALID.format(expires="2027-01-31"))
        known = {"source": 1, "severity": "high", "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}
        self.assertEqual(self.gate(self.chain(tail=[known, "cli"]), path)[0], 0)

    def test_unknown_package_severity_blocks(self) -> None:
        self.assertEqual(self.gate(json.dumps({"vulnerabilities": {"pkg": {"via": []}}}))[0], 1)

    def test_expired_exception_blocks_the_run(self) -> None:
        path = write(VALID.format(expires="2026-12-01"))
        self.assertEqual(self.gate(npm_report("low"), path)[0], 1)


if __name__ == "__main__":
    unittest.main()
