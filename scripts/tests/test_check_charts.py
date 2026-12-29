"""scripts/check_charts.sh runs every part by default, one with --only, and fails when a part fails (SHOP-089). The tools
are replaced by programs that write down what was started; the real checks are not run here."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HELM = 'case "$1" in version) echo "$HELM_VERSION" ;; template) echo "enableServiceLinks: false" ;; esac'
DOCKER = 'case "$*" in */broken:*) echo enableServiceLink; exit 1 ;; esac'
TRIVY = """mkdir -p "$2"
case "$3" in
  */broken) echo '{"Results":[{"Target":"a","Misconfigurations":[{"ID":"x"}]}]}' >"$2/trivy.json"; exit 1 ;;
  *) echo '{"Results":[{"Target":"a"},{"Target":"b"}]}' >"$2/trivy.json" ;;
esac"""
PARTS = {"charts": "python3 tests/charts", "argocd": "check_argocd.sh", "monitoring": "check_monitoring.sh"}


@unittest.skipUnless(shutil.which("jq") and shutil.which("bash"), "needs jq and bash")
class PartTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for name in ("scripts/check_charts.sh", "scripts/kubeconform.sh", "deployment/kubernetes/versions.env"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / name, self.root / name)
        for name, text in {
            "bin/helm": HELM, "bin/docker": DOCKER, "scripts/trivy_scan.sh": TRIVY, "bin/python3": 'echo "python3 ${@: -1}" >>"$RAN"',
            "scripts/check_argocd.sh": 'echo check_argocd.sh >>"$RAN"', "scripts/check_monitoring.sh": 'echo check_monitoring.sh >>"$RAN"',
        }.items():  # fmt: skip
            self.program(name, text)

    def program(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/usr/bin/env bash\n{text}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, *args: str) -> tuple[int, list[str]]:
        ran = self.root / "ran"
        ran.write_text("", encoding="utf-8")
        pins = dict(line.split("=", 1) for line in (REPO / "deployment/kubernetes/versions.env").read_text().splitlines() if line.startswith("HELM_VERSION="))
        env = {**os.environ, **pins, "HOME": str(self.root), "PATH": f"{self.root}/bin:{os.environ['PATH']}", "RAN": str(ran)}
        run = subprocess.run(["bash", str(self.root / "scripts/check_charts.sh"), *args], env=env, capture_output=True, text=True, check=False)
        return run.returncode, [line.replace(f"{self.root}/", "") for line in ran.read_text(encoding="utf-8").splitlines()]

    def test_everything_is_the_default(self) -> None:
        self.assertEqual(self.run_script(), (0, list(PARTS.values())))
        self.assertEqual(self.run_script(str(self.root / "out")), (0, list(PARTS.values())))

    def test_one_part(self) -> None:
        for part, trace in PARTS.items():
            self.assertEqual(self.run_script("--only", part, str(self.root / "out")), (0, [trace]), part)

    def test_an_unknown_part_runs_nothing(self) -> None:
        for args in (("--only", "alerts"), ("--only", ""), ("--only",), ("--only", "charts", "--fast")):
            self.assertEqual(self.run_script(*args), (1, []), args)

    def test_a_part_that_fails_fails_the_script(self) -> None:
        for part, name in (("charts", "bin/python3"), ("argocd", "scripts/check_argocd.sh"), ("monitoring", "scripts/check_monitoring.sh")):
            text = (self.root / name).read_text(encoding="utf-8")
            self.program(name, "exit 3")
            self.assertNotEqual(self.run_script("--only", part)[0], 0, part)
            self.assertNotEqual(self.run_script()[0], 0, part)
            (self.root / name).write_text(text, encoding="utf-8")

    def test_every_file_of_the_monitoring_tests_runs_and_can_fail_the_part(self) -> None:
        shutil.copy(REPO / "scripts/check_monitoring.sh", self.root / "scripts/check_monitoring.sh")
        (self.root / "bin/python3").unlink()  # the real one
        self.program("bin/kubectl", 'echo "automountServiceAccountToken: false"')
        self.program("bin/docker", 'case "$*" in */broken:*) echo automountServiceAccountTokens; exit 1 ;; esac')
        names = ["test_a.py", "test_b.py", "test_c.py"]
        for name in names:
            self.program(f"tests/monitoring/{name}",
                         f"import os, unittest\nclass T(unittest.TestCase):\n    def test(self): open(os.environ['RAN'], 'a').write('{name}\\n')")
        code, ran = self.run_script("--only", "monitoring")
        self.assertEqual((code, sorted(ran)), (0, names))
        for text in ("import unittest\nclass T(unittest.TestCase):\n    def test(self): self.fail()", "import missing_module", "# no test"):
            self.program("tests/monitoring/test_b.py", text)
            code, ran = self.run_script("--only", "monitoring")
            self.assertEqual((code != 0, sorted(ran)), (True, ["test_a.py", "test_c.py"]), text)


if __name__ == "__main__":
    unittest.main()
