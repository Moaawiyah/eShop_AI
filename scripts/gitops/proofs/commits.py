"""Commits for the proofs, in a throwaway copy: the repository of this checkout gets neither files nor commits."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from cluster_proofs.core import REPO, Target

from .. import applications, install

AUTHOR = (
    "-c",
    "user.name=proof",
    "-c",
    "user.email=proof@example.test",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "core.hooksPath=/dev/null",
)


class Commits:
    def __init__(self, target: Target, base: str) -> None:
        self.target, self.base = target, base
        self.temporary = tempfile.TemporaryDirectory()
        self.folder = Path(self.temporary.name) / "copy"

    def __enter__(self) -> Commits:
        subprocess.run(["git", "clone", "--quiet", "--shared", "--no-checkout", str(REPO), str(self.folder)], check=True)
        self.git("checkout", "--quiet", "--detach", self.base)
        return self

    def __exit__(self, *_: object) -> None:
        """Whatever happened: back to the commit that was deployed before."""
        try:
            self.publish(self.base)
        finally:
            self.temporary.cleanup()

    def git(self, *args: str) -> str:
        run = subprocess.run(["git", *AUTHOR, *args], cwd=self.folder, capture_output=True, text=True, check=True)
        return run.stdout.strip()

    def commit(self, message: str, **files: str) -> str:
        """Adds these files (`__` stands for `/`) to the last commit. Nothing is published yet."""
        for name, text in files.items():
            path = self.folder / name.replace("__", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", message)
        return self.git("rev-parse", "HEAD")

    def revert(self) -> str:
        """A new commit with the content of the first, as a merged revert would be."""
        self.git("read-tree", "-u", "--reset", self.base)
        self.git("commit", "--quiet", "--allow-empty", "--message", "revert")
        return self.git("rev-parse", "HEAD")

    def offer(self, commit: str) -> None:
        install.send(self.target, commit, self.folder)

    def publish(self, commit: str) -> None:
        """Argo CD deploys this commit by itself; returns when both Applications are healthy with it."""
        self.offer(commit)
        for name, seconds in applications.APPLICATIONS.items():
            applications.refresh(self.target, name)
            applications.wait_for(self.target, name, seconds)
            if (found := applications.live(self.target, name)["status"]["sync"]["revision"]) != commit:
                raise RuntimeError(f"{name} is at {found[:12]} and not at {commit[:12]}")
