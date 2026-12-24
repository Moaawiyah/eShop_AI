"""scripts/scan_released.sh (rel-05) with a stub `docker` and a stub scanner."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scan_released.sh"
DOCKER = r"""#!/usr/bin/env bash
set -eu
echo "$*" >> "$STUB_REGISTRY/.calls"
case "$1" in
  buildx) file="$STUB_REGISTRY/$(printf '%s' "$4" | tr '/:@' '___')"; [ -f "$file" ] || exit 1; cat "$file" ;;
  save) echo "$4" > "$3" ;;
  *) : ;;
esac
"""
SCANNER = r"""#!/usr/bin/env bash
set -eu
echo "$HIGH_GATE $(cat "$2")" >> "$STUB_REGISTRY/.scans"
mkdir -p "$3"; echo "summary of $(cat "$2")" > "$3/summary.md"
if [ -n "${STUB_CRITICAL:-}" ] && grep -q "$STUB_CRITICAL" "$2"; then exit 1; fi
"""


@unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
class ScanReleasedTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, body in (("docker", DOCKER), ("scanner", SCANNER)):
            (self.root / name).write_text(body, encoding="utf-8")
            (self.root / name).chmod(0o755)
        for image in ("backend", "frontend"):
            for version, digit in (("0.1.0", "1"), ("0.2.0", "1"), ("0.2.1", "2")):
                ref = f"ghcr.io/owner/eshop-ai-{image}:{version}"
                index = {"manifests": [{"digest": f"sha256:{image}{digit}",
                                        "platform": {"os": "linux", "architecture": "amd64"}}]}
                (self.root / re.sub(r"[/:@]", "_", ref)).write_text(json.dumps(index), encoding="utf-8")

    def scan(self, *versions: str, **env: str) -> subprocess.CompletedProcess[str]:
        full = {**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}", "STUB_REGISTRY": str(self.root),
                "OWNER": "Owner", "TRIVY_SCAN": str(self.root / "scanner"), **env}
        return subprocess.run(["bash", str(SCRIPT), str(self.root / "out"), *versions], env=full,
                              capture_output=True, text=True)

    def scans(self) -> list[str]:
        return (self.root / ".scans").read_text(encoding="utf-8").splitlines()

    def test_each_published_digest_is_scanned_once_and_only_critical_blocks(self) -> None:
        result = self.scan("0.1.0", "0.2.0", "0.2.1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.scans()), 4)  # two images, two distinct digests each
        self.assertTrue(all(s.startswith("report ") and "@sha256:" in s for s in self.scans()))

    def test_a_finding_fails_after_every_image_was_scanned(self) -> None:
        result = self.scan("0.2.0", "0.2.1", STUB_CRITICAL="backend1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(self.scans()), 4)
        self.assertIn("::error::", result.stdout)

    def test_a_release_without_an_image_fails(self) -> None:
        self.assertEqual(self.scan("9.9.9").returncode, 1)

    def test_no_releases_is_not_a_pass(self) -> None:
        self.assertNotEqual(self.scan().returncode, 0)


if __name__ == "__main__":
    unittest.main()
