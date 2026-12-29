"""A web page of somebody else must not read Prometheus while `monitoring ui` runs (SHOP-089): the real program with the
arguments of the manifest, in a throwaway container without a network."""

from __future__ import annotations

import subprocess
import time
import unittest
import uuid

import support
from monitoring import manifests


class OriginTests(unittest.TestCase):
    def test_only_its_own_page_may_read_the_answers(self) -> None:
        deployment = next(d for d in manifests.documents() if (d["kind"], d["metadata"]["name"]) == ("Deployment", "prometheus"))
        name = f"eshop-origin-test-{uuid.uuid4().hex[:8]}"
        self.addCleanup(subprocess.run, ["docker", "rm", "-f", "-v", name], capture_output=True, check=False)
        subprocess.run(["docker", "run", "-d", "--name", name, "--network=none", "--read-only", "--cap-drop=ALL", "--memory=320m", "--user=65534:65534",
                        "--tmpfs=/prometheus:uid=65534", "-v", f"{manifests.FOLDER / 'prometheus'}:/etc/prometheus:ro",
                        support.pins()["PROMETHEUS_IMAGE"], *deployment["spec"]["template"]["spec"]["containers"][0]["args"]],
                       capture_output=True, check=True, timeout=120)  # fmt: skip

        def headers(origin: str) -> str:
            run = subprocess.run(["docker", "exec", name, "wget", "-S", "-O", "/dev/null", f"--header=Origin: {origin}",
                                  "http://127.0.0.1:9090/api/v1/query?query=1"], capture_output=True, text=True, check=False, timeout=30)  # fmt: skip
            return run.stderr.lower()

        for _ in range(60):
            if "200 ok" in headers("http://127.0.0.1:9090"):
                break
            time.sleep(0.5)
        self.assertIn("access-control-allow-origin: http://127.0.0.1:9090", headers("http://127.0.0.1:9090"))
        for origin in ("https://example.test", "http://127.0.0.1:3000", "http://127.0.0.1:9090.example.test", "http://127x0.0.1:9090", "null"):
            found = headers(origin)
            self.assertIn("200 ok", found)
            self.assertNotIn("access-control-allow-origin", found, origin)


if __name__ == "__main__":
    unittest.main()
