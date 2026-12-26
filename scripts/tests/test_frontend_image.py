"""The frontend image serves `public/` (SHOP-025 demo images).

Next.js standalone output leaves out `public/`; the runtime stage must copy
it, or product images return 404 in the container while working in
`npm run dev`.
"""

from __future__ import annotations

import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
