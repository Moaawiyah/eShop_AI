"""scripts/kubeconform.sh repeats only what a broken connection caused. `docker` is replaced by a program that gives the
answers of a list, one per run; the messages are those of kubeconform v0.8.0."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
# The image is missing at first, as in CI: a run without a pull before it reports that, between the messages of kubeconform.
DOCKER = """if [ "$1" = image ]; then [ -e "$DIR/image" ]; exit; fi
if [ "$1" = pull ]; then touch "$DIR/image"; echo "docker: pulled"; exit; fi
[ -e "$DIR/image" ] || { touch "$DIR/image"; echo "Unable to find image 'kubeconform' locally"; }
n=$(($(cat "$DIR/runs" 2>/dev/null || echo 0) + 1)); echo "$n" >"$DIR/runs"; echo "$*" >>"$DIR/arguments"
cat "$DIR/answer$n"; grep -q 'Invalid: 0, Errors: 0' "$DIR/answer$n" """
URL = "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/abc/v1-standalone-strict"
DOWNLOAD = f'/manifests/a.yaml - Service x failed validation: failed downloading schema at {URL}/service-v1.json: Get "{URL}/service-v1.json": giving up'
INVALID = f"/manifests/a.yaml - Service y is invalid: problem validating schema. Check JSON formatting: jsonschema validation failed with '{URL}/service-v1.json#'"
UNKNOWN = "/manifests/a.yaml - Nonsense z failed validation: could not find schema for Nonsense"
FORBIDDEN = f"/manifests/a.yaml - Service x failed validation: error while downloading schema at {URL}/service-v1.json - received HTTP status 403"


def answer(*lines: str, invalid: int = 0, errors: int = 0) -> str:
    return "\n".join([*lines, f"Summary: 9 resources found in 1 file - Valid: 5, Invalid: {invalid}, Errors: {errors}, Skipped: 0"])


GOOD, BROKEN = answer(), answer(DOWNLOAD, DOWNLOAD, errors=2)


class ConformTests(unittest.TestCase):
    def conform(self, *answers: str, schemas: str = "") -> tuple[int, int, str]:
        """Exit code, number of runs, output. A run beyond the list has no answer and fails."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for name, text in (("docker", DOCKER), ("sleep", 'echo "$1" >>"$DIR/pauses"')):
            (root / name).write_text(f"#!/usr/bin/env bash\n{text}\n", encoding="utf-8")
            (root / name).chmod(0o755)
        for number, text in enumerate(answers, start=1):
            (root / f"answer{number}").write_text(text + "\n", encoding="utf-8")
        env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "DIR": str(root), "KUBERNETES_SCHEMAS_COMMIT": "abc", "KUBERNETES_VERSION": "v1",
               "KUBECONFORM_IMAGE": "kubeconform"}  # fmt: skip
        script = f'set -euo pipefail; source "{SCRIPTS}/kubeconform.sh"; conform /m "$DIR/cache" {schemas}; echo reached'
        run = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode == 0, "reached" in run.stdout, run.stderr)
        runs = int((root / "runs").read_text(encoding="utf-8"))
        pauses = (root / "pauses").read_text(encoding="utf-8").split() if (root / "pauses").exists() else []
        self.assertEqual(pauses, ["10"] * (runs - 1))
        self.arguments = (root / "arguments").read_text(encoding="utf-8")
        return run.returncode, runs, run.stdout

    def test_a_good_answer_is_asked_for_once(self) -> None:
        self.assertEqual(self.conform(GOOD)[:2], (0, 1))
        self.assertIn(" -strict -summary -cache /cache ", self.arguments)
        self.assertNotIn("CustomResourceDefinition", self.arguments)
        self.conform(GOOD, schemas="/s")
        self.assertIn("-v /s:/schemas:ro", self.arguments)
        self.assertIn("-skip CustomResourceDefinition", self.arguments)

    def test_a_failed_download_is_repeated(self) -> None:
        code, runs, output = self.conform(BROKEN, GOOD)
        self.assertEqual((code, runs), (0, 2))
        self.assertIn("failed downloading schema", output)  # the first answer stays visible
        self.assertEqual(self.conform(BROKEN, BROKEN, GOOD)[:2], (0, 3))

    def test_a_download_that_keeps_failing_stays_red(self) -> None:
        self.assertEqual(self.conform(BROKEN, BROKEN, BROKEN, GOOD)[:2], (1, 3))

    def test_everything_else_fails_at_once(self) -> None:
        cases = {
            "invalid": answer(INVALID, invalid=1),
            "unknown kind": answer(UNKNOWN, errors=1),
            "refused": answer(FORBIDDEN, errors=1),
            "invalid and download": answer(INVALID, DOWNLOAD, invalid=1, errors=1),
            "unknown kind and download": answer(UNKNOWN, DOWNLOAD, errors=2),
            "invalid only in the sum": answer(DOWNLOAD, invalid=1, errors=1),
            "more errors than messages": answer(DOWNLOAD, errors=2),
            "another message": answer(DOWNLOAD, "docker: something else", errors=1),
            "no sum": DOWNLOAD,
            "nothing": "",
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self.conform(text, GOOD)[:2], (1, 1))

    def test_an_invalid_object_after_a_failed_download_ends_it(self) -> None:
        self.assertEqual(self.conform(BROKEN, answer(INVALID, invalid=1), GOOD)[:2], (1, 2))

    def test_the_three_scripts_use_it_and_nothing_is_ignored(self) -> None:
        for name in ("charts", "argocd", "monitoring"):
            text = (SCRIPTS / f"check_{name}.sh").read_text(encoding="utf-8")
            self.assertIn('source "$ROOT/scripts/kubeconform.sh"', text)
            self.assertNotIn("KUBECONFORM_IMAGE", text)
            self.assertEqual(text.count('conform "$out/'), 2, name)
            self.assertIn('rm -rf "$out/schema-cache"', text)
        self.assertNotIn("ignore-missing-schemas", "".join(path.read_text(encoding="utf-8") for path in SCRIPTS.glob("*.sh")))


if __name__ == "__main__":
    unittest.main()
