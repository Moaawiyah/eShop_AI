"""Source frames in the Playwright output, hidden from the generic detectors (SHOP-082; AC-036).

A failing test makes Playwright print the lines of the source around the failure, such as
`> 52 |   password: customer.password,`, which read like a logged secret. Such a line is ignored only
when its code is exactly the line with that number in the file the frame names under `tests/e2e`, only
in `playwright.log`, and only for the pattern detectors: the search for secret values sees every line.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

E2E = Path(__file__).resolve().parents[1] / "tests" / "e2e"
FRAME_LOGS = ("playwright.log",)
# `  1) [desktop] › specs/x.spec.ts:23:1 › title`: the test file of the failure that follows.
HEADER = re.compile(r"^\s+\d+\) .*?› ((?:specs/|capture-check/)?[\w./-]+\.ts):\d+:\d+ ›")
RETRY = re.compile(r"^\s+Retry #\d+")
# `   at ../support/api.ts:52` above a frame from another file; stack lines end in line:column.
NAMED = re.compile(r"^\s+at (\.{0,2}[\w./-]+\.ts):\d+$")
STACK = re.compile(r"^\s+at .*:\d+:\d+\)?$")
FRAME = re.compile(r"^\s*(?:> )?\s*(\d+) \|(?: (.*))?$")


@lru_cache(maxsize=64)
def _source(name: str) -> tuple[str, ...]:
    for base in (E2E, E2E / "specs"):
        path = (base / name).resolve()
        if path.is_relative_to(E2E) and "node_modules" not in path.parts and path.is_file():
            return tuple(path.read_text(encoding="utf-8", errors="replace").split("\n"))
    return ()


class Frames:
    """Follows one Playwright log line by line; `is_source` says whether a line is a source frame."""

    def __init__(self) -> None:
        self._test_file = self._file = ""

    def is_source(self, line: str) -> bool:
        line = line.rstrip("\r\n")
        if header := HEADER.match(line):
            self._test_file = self._file = header[1]
        elif RETRY.match(line) or STACK.match(line):
            self._file = self._test_file
        elif named := NAMED.match(line):
            self._file = named[1]
        elif (frame := FRAME.match(line)) and self._file:
            source, number = _source(self._file), int(frame[1])
            return 0 < number <= len(source) and source[number - 1] == (frame[2] or "")
        return False
