"""No change to the Bash guard may lose a block. `guard_main_verdicts.json` holds the commands the
guard of main (30be55d, before the keyword and punctuation checks) denied or asked about, over a set
of shell constructs. The strings are only classified, never executed."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from test_claude_hooks import decision

BASELINE = json.loads(Path(__file__).with_name("guard_main_verdicts.json").read_text(encoding="utf-8"))
RANK = {None: 0, "ask": 1, "deny": 2}


class GuardBaselineTests(unittest.TestCase):
    def test_nothing_main_stopped_passes_now(self) -> None:
        self.assertGreater(len(BASELINE["deny"]), 150)
        for expected, commands in BASELINE.items():
            for command in commands:
                with self.subTest(command=command):
                    self.assertGreaterEqual(RANK[decision(command)], RANK[expected])


if __name__ == "__main__":
    unittest.main()
