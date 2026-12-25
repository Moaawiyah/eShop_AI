#!/usr/bin/env python3
"""Prove that the log leakage scan sees what the browser writes (SHOP-082; AC-036).

Runs tests/e2e/capture-check, which puts three random canaries through `console.log`, an uncaught
error and a request URL, then scans the captured file. It passes only when the scan finds all
three and neither Playwright's output nor the scan shows a value. Needs `npm ci` in tests/e2e and
an installed Chromium; no stack. Standard library only.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
E2E = SCRIPTS.parent / "tests" / "e2e"
CHANNELS = ("CONSOLE", "ERROR", "URL")
LOG = "browser-console.log"


def main() -> int:
    canaries = {name: f"cnry-{secrets.token_hex(16)}" for name in CHANNELS}
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        (root / "logs").mkdir()
        wanted = root / "secrets.txt"
        wanted.write_text("".join(f"{name}\t{value}\n" for name, value in canaries.items()))
        env = {**os.environ, "E2E_BROWSER_LOG": str(root / "logs" / LOG), "E2E_CAPTURE_OUTPUT": str(root / "out")}
        env |= {f"E2E_CANARY_{name}": value for name, value in canaries.items()}
        env.pop("E2E_SECRETS_FILE", None)
        run = subprocess.run(
            ["npx", "playwright", "test", "-c", "playwright.capture.config.ts"],
            cwd=E2E, env=env, capture_output=True, text=True, check=False,
        )
        scan = subprocess.run(
            [sys.executable, str(SCRIPTS / "log_leak_scan.py"), "--secrets-file", str(wanted),
             "--expect", LOG, str(root / "logs")],
            capture_output=True, text=True, check=False,
        )
    shown = run.stdout + run.stderr + scan.stdout + scan.stderr
    if any(value in shown for value in canaries.values()):
        print("e2e_capture_check: a canary value was printed", file=sys.stderr)
        return 1
    print(scan.stdout + scan.stderr)
    missed = [name for name in CHANNELS if f"secret [{name}]" not in scan.stdout]
    if run.returncode or scan.returncode != 1 or missed:
        print(run.stdout + run.stderr)
        print(f"e2e_capture_check: failed, not found: {missed}", file=sys.stderr)
        return 1
    print("e2e_capture_check: the scan found the console, page error and URL canaries")
    return 0


if __name__ == "__main__":
    sys.exit(main())
