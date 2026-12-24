"""The commands of RELEASE_CHECKLIST.md section 4.1 (rel-01), run as pasted with stub tools."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKLIST = (ROOT / "docs" / "releases" / "RELEASE_CHECKLIST.md").read_text(encoding="utf-8")
SECTION = CHECKLIST.split("### 4.1 ", 1)[1].split("\n## 5.", 1)[0]
BLOCKS = re.findall(r"```bash\n(.*?)```", SECTION, re.S)
# zsh is the default shell on macOS; a runner without it checks bash only (no skip).
SHELLS = [s for s in ("bash", "zsh") if shutil.which(s)]
STUB = r"""#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB/calls"
case "$(basename "$0") $*" in *"$STUB_FAIL"*) exit 1 ;; esac
"""


class RunbookCommandTests(unittest.TestCase):
    def paste(self, shell: str, block: str, fail: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            for tool in ("docker", "git", "bash", "python3", "mkdir", "cp", "ls"):
                (Path(tmp) / tool).write_text(STUB, encoding="utf-8")
                (Path(tmp) / tool).chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "STUB": tmp, "STUB_FAIL": fail}
            script = f"P=shop OLD=0.2.0 NEW=0.2.1 DUMP=x.dump\n{block}\necho shell-still-open\n"
            path = shutil.which(shell)
            assert path
            result = subprocess.run([path, "-f", "-c", script] if shell == "zsh" else [path, "-c", script],
                                    env=env, capture_output=True, text=True, cwd=tmp)
            self.assertIn("shell-still-open", result.stdout, result.stderr)
            calls = Path(tmp) / "calls"
            return calls.read_text(encoding="utf-8") if calls.exists() else ""

    def test_nothing_runs_after_a_failed_pull(self) -> None:
        pulling = [b for b in BLOCKS if "docker pull" in b]
        self.assertGreaterEqual(len(pulling), 3)  # upgrade, rollback, restore
        for shell in SHELLS:
            for block in pulling:
                self.assertIn("compose -p shop up", self.paste(shell, block, "never-fails"))
                for image in ("backend", "frontend"):
                    calls = self.paste(shell, block, f"pull --platform linux/amd64 ghcr.io/moaawiyah/eshop-ai-{image}")
                    self.assertNotRegex(calls, r"docker (tag|compose -p shop up)", block)

    def test_nothing_runs_after_a_failed_backup_or_restore(self) -> None:
        for shell in SHELLS:
            for script, after in (("db_backup.sh", "git switch"), ("db_restore.sh", "git switch")):
                (block,) = [b for b in BLOCKS if f"bash ../eshop-tools/{script} " in b]
                self.assertNotIn(after, self.paste(shell, block, script), block)

    def test_the_scripts_come_from_main_while_a_release_is_checked_out(self) -> None:
        (block,) = [b for b in BLOCKS if "bash ../eshop-tools/db_backup.sh " in b]
        self.assertTrue(block.startswith("git fetch --tags origin &&"))
        for script in ("db_backup.sh", "db_restore.sh"):
            self.assertIn(f"git show origin/main:scripts/{script} > ../eshop-tools/{script} &&", block)

    def test_blocks_paste_into_an_interactive_shell(self) -> None:
        for block in BLOCKS:
            self.assertNotRegex(block, r"(?m)(^|\s)#", "interactive zsh does not treat # as a comment")
            self.assertNotRegex(block, r"<[a-z ]+>", "a <placeholder> is a redirection in a shell")

    def test_every_pull_names_the_published_platform(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "images.yml").read_text(encoding="utf-8")
        if not re.search(r"(?m)^  PUBLISH_PLATFORMS: amd64 *(#|$)", workflow):
            return  # several architectures are published: the native pull works
        pulls = re.findall(r"docker pull [^`\n]*", CHECKLIST)
        self.assertTrue(pulls)
        for pull in pulls:
            self.assertIn("--platform linux/amd64", pull)


if __name__ == "__main__":
    unittest.main()
