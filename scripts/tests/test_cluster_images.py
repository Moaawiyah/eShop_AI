"""The files of an image that `cluster.sh images COMMIT` builds can be read by the user of the image, whatever the umask of the
caller (M8-UMASK): with 077 the migration once found an empty configuration. No cluster and no Docker: stubs, but the real Git and tar."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_cluster as cluster

GIT = shutil.which("git")
ARCHIVE = f"""#!/usr/bin/env bash
case "$*" in
  *rev-parse*) echo 0123456789ab ;;
  *archive*) exec "{GIT}" -C "{cluster.REPO}" archive HEAD backend/alembic.ini backend/migrations frontend/package.json ;;
esac
"""
# Lists what others may not read at the moment of the build, and answers for the image itself as it is told.
DOCKER = """
case "$*" in
  "buildx build"*) find "${!#}" -type f | wc -l >> "$STUB_LOG.files"; find "${!#}" ! -perm -004 >> "$STUB_LOG.hidden" ;;
  "run "*eshop-local/frontend*) exit "${STUB_READABLE:-0}" ;;
esac
"""


class ReadableTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        for name in ("docker", "kind", "helm", "kubectl"):
            (self.home / name).write_text(cluster.STUB.format(name=name) + (DOCKER if name == "docker" else ""), encoding="utf-8")
        (self.home / "git").write_text(ARCHIVE, encoding="utf-8")
        copy = self.home / "copy"
        for part in ("scripts/cluster_proofs", "deployment/kubernetes"):
            shutil.copytree(cluster.REPO / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(cluster.SCRIPT, copy / "scripts")
        (copy / "scripts" / "trivy_scan.sh").write_text('#!/usr/bin/env bash\nfor gate in critical high; do echo "{}" > "$3/gate-$gate.json"; done\n',
                                                        encoding="utf-8")  # fmt: skip
        for path in (*(self.home / name for name in ("docker", "kind", "helm", "kubectl", "git")), copy / "scripts" / "trivy_scan.sh"):
            path.chmod(0o755)

    def images(self, umask: int, **env: str) -> tuple[int, str]:
        run = subprocess.run(["bash", str(self.home / "copy/scripts/cluster.sh"), "images", "0123456"], capture_output=True, text=True, check=False,
                             umask=umask, env={"PATH": f"{self.home}:{cluster.os.environ['PATH']}", "HOME": str(self.home), "STUB_LOG": str(self.home / "log"),
                                  "STUB_CLUSTER": "abc\n",
                                  "STUB_MARK": f"{self.home}/copy/.cluster/eshop/kind-cluster.yaml:/etc/eshop-ai-cluster.yaml:ro"} | env)  # fmt: skip
        return run.returncode, run.stdout + run.stderr

    def test_the_umask_of_the_caller_does_not_reach_the_image(self) -> None:
        for umask in (0o022, 0o077):
            code, output = self.images(umask)
            self.assertEqual(code, 0, output)
            self.assertGreater(int((self.home / "log.files").read_text(encoding="utf-8").split()[-2]), 10)
            self.assertEqual((self.home / "log.hidden").read_text(encoding="utf-8"), "", oct(umask))

    def test_an_image_whose_user_cannot_read_a_file_is_not_loaded(self) -> None:
        code, output = self.images(0o022, STUB_READABLE="1")
        self.assertEqual((code, "eshop-local/frontend:0123456789ab" in output and "cannot read" in output), (1, True), output)
        self.assertEqual((self.home / "log").read_text(encoding="utf-8").count("kind load"), 1)  # only the backend


if __name__ == "__main__":
    unittest.main()
