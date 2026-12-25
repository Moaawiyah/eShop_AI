"""The end-to-end jobs install Chromium without apt unless a shared library is missing (SHOP-080).
npx, ldd and timeout are stubs: nothing is downloaded or installed."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ci_chromium_deps.sh"
NPX = '#!/bin/sh\necho "$*" >> "$STUB/calls"\n[ "$2" != install-deps ] || [ "$REPAIRS" != yes ] || : > "$STUB/installed"\n'
LDD = '#!/bin/sh\n[ "$MISSING" != broken ] || exit 1\nif [ "$MISSING" = yes ] && [ ! -f "$STUB/installed" ]; then echo "  libnss3.so => not found"; fi\n'
TIMEOUT = '#!/bin/sh\nshift\nexec "$@"\n'


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class ChromiumDependencyTests(unittest.TestCase):
    def run_script(self, missing: str = "no", repairs: str = "no", browser: bool = True) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for name, body in (("npx", NPX), ("ldd", LDD), ("timeout", TIMEOUT)):
                (root / name).write_text(body)
                (root / name).chmod(0o755)
            if browser:
                (root / "browsers" / "chromium-1").mkdir(parents=True)
                (root / "browsers" / "chromium-1" / "chrome").write_text("")
            else:
                (root / "browsers").mkdir()
            env = {**os.environ, "PATH": f"{root}{os.pathsep}{os.environ['PATH']}", "STUB": str(root),
                   "PLAYWRIGHT_BROWSERS_PATH": str(root / "browsers"), "MISSING": missing, "REPAIRS": repairs}
            result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, check=False)
            return result.returncode, (root / "calls").read_text()

    def test_apt_is_not_used_when_every_library_is_present(self) -> None:
        self.assertEqual(self.run_script(), (0, "playwright install chromium\n"))

    def test_a_missing_library_is_installed_and_checked_again(self) -> None:
        code, calls = self.run_script(missing="yes", repairs="yes")
        self.assertEqual(code, 0)
        self.assertIn("playwright install-deps chromium", calls)

    def test_a_library_still_missing_or_no_browser_fails(self) -> None:
        self.assertNotEqual(self.run_script(missing="yes")[0], 0)
        self.assertNotEqual(self.run_script(browser=False)[0], 0)

    def test_a_failing_ldd_fails(self) -> None:
        self.assertNotEqual(self.run_script(missing="broken")[0], 0)


if __name__ == "__main__":
    unittest.main()
