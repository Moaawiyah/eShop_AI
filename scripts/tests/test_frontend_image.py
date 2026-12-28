"""The frontend image serves `public/` (SHOP-025 demo images).

Next.js standalone output leaves out `public/`; the runtime stage must copy
it, or product images return 404 in the container while working in
`npm run dev`.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chart_checks.probes import DRAIN

REPO = Path(__file__).resolve().parents[2]


class FrontendImageTests(unittest.TestCase):
    def test_runtime_stage_copies_public_assets(self) -> None:
        dockerfile = (REPO / "frontend/Dockerfile").read_text(encoding="utf-8")
        runtime = dockerfile.split("AS runtime", 1)[1]
        self.assertIn("/app/public ./public", runtime)

    def test_health_check_probes_the_health_route_not_a_page(self) -> None:
        dockerfile = (REPO / "frontend/Dockerfile").read_text(encoding="utf-8")
        check = dockerfile.split("HEALTHCHECK", 1)[1].split("\nCMD ", 1)[0]
        self.assertIn("http://127.0.0.1:3000/healthz", check)

    def test_demo_placeholders_exist(self) -> None:
        placeholders = sorted((REPO / "frontend/public/demo/placeholders").glob("*.svg"))
        self.assertEqual(len(placeholders), 8)

    def test_server_starts_with_the_json_log_preload_first(self) -> None:
        dockerfile = (REPO / "frontend/Dockerfile").read_text(encoding="utf-8")
        command = dockerfile.rsplit("\nCMD ", 1)[1]
        self.assertLess(command.index("json-logs.cjs"), command.index("trusted-proxy.cjs"))

    def test_server_starts_with_the_drain_preload(self) -> None:
        """Without it the chart's stop hook would create a file that nobody reads (SHOP-086)."""
        dockerfile = (REPO / "frontend/Dockerfile").read_text(encoding="utf-8")
        command = json.loads(dockerfile.rsplit("\nCMD ", 1)[1])
        self.assertIn(("--require", "./server/drain.cjs"), list(zip(command, command[1:], strict=False)))
        self.assertLess(command.index("./server/drain.cjs"), command.index("server.js"))

    def test_both_servers_look_for_the_file_that_the_chart_creates(self) -> None:
        """The chart sets no DRAIN_FILE; its own check holds both hooks to this command."""
        created = re.findall(r"touch (\S+)", DRAIN["preStop"]["exec"]["command"][-1])
        for name, pattern in {"frontend/server/drain.cjs": r'process\.env\.DRAIN_FILE \|\| "([^"]+)"',
                              "backend/app/core/settings.py": r'drain_file: str = Field\(default="([^"]+)"'}.items():  # fmt: skip
            with self.subTest(name):
                self.assertEqual(re.findall(pattern, (REPO / name).read_text(encoding="utf-8")), created)


if __name__ == "__main__":
    unittest.main()
