"""docs/DEMO.md stays in step with the import rules of the API (ui-02).

Standard library only, so it runs for documentation-only changes too: the rules are read from the
validator's source, not copied here.
"""

from __future__ import annotations

import ast
import csv
import io
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VALIDATION = ROOT / "backend/app/modules/imports/validation.py"
DEMO = (ROOT / "docs/DEMO.md").read_text(encoding="utf-8")


def constant(name: str) -> ast.expr:
    for node in ast.parse(VALIDATION.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
            return node.value
    raise AssertionError(f"{name} is no longer defined in {VALIDATION.name}")


class DemoImportTest(unittest.TestCase):
    def test_every_import_source_of_the_script_is_accepted(self) -> None:
        pattern = constant("SOURCE_PATTERN")
        assert isinstance(pattern, ast.Call)
        reserved = constant("RESERVED_SOURCES")
        assert isinstance(reserved, ast.Call)
        sources = re.findall(r"\bsource `([^`]+)`", DEMO)
        self.assertTrue(sources, "the demo script names no import source")
        for source in sources:
            self.assertRegex(source, f"^(?:{ast.literal_eval(pattern.args[0])})$")
            self.assertNotIn(source, ast.literal_eval(reserved.args[0]), "reserved source")

    def test_the_prepared_csv_uses_only_known_columns(self) -> None:
        found = re.search(r"<<'PY' > \S+\n(.*?)\nPY\n", DEMO, re.DOTALL)
        assert found is not None, "the CSV generator is gone from the demo script"
        out = subprocess.run(
            [sys.executable, "-I", "-c", found[1]], capture_output=True, text=True, check=True
        ).stdout
        rows = csv.DictReader(io.StringIO(out))
        self.assertEqual(len(list(rows)), 61)
        self.assertLessEqual(set(rows.fieldnames or ()), column_names())


def column_names() -> set[str]:
    return {
        node.value
        for node in ast.walk(constant("KNOWN_COLUMNS"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


if __name__ == "__main__":
    unittest.main()
