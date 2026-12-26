"""Which commit Argo CD follows, and which image tag that commit asks for."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass

from cluster_proofs.core import REPO

REPOSITORY = "https://github.com/Moaawiyah/eShop_AI.git"
BRANCH = "main"
LOCAL_REPOSITORY = "git://git-source.argocd.svc.cluster.local/eshop.git"  # deployment/argocd/local-source.yaml
LOCAL_BRANCH = "local"
TAG_FILE = "deployment/helm/eshop-app/values-image.yaml"
TAG_LINE = re.compile(r'^  tag: "([0-9a-f]{12})"$', re.M)
REVISION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")


class Refused(Exception):
    """Something is missing or not allowed; the text tells what to do."""


def git(*args: str) -> str:
    """No credentials and no questions: the repository is public."""
    run = subprocess.run(["git", "-c", "credential.helper=", *args], cwd=REPO, capture_output=True, text=True,
                         check=False, env=os.environ | {"GIT_TERMINAL_PROMPT": "0"})  # fmt: skip
    if run.returncode != 0:
        raise Refused(f"git {args[0]}: {run.stderr.strip()[-400:]}")
    return run.stdout.strip()


@dataclass(frozen=True)
class Source:
    url: str
    revision: str  # the branch that Argo CD follows
    commit: str  # where that branch is now

    @property
    def is_main(self) -> bool:
        return (self.url, self.revision) == (REPOSITORY, BRANCH)


def resolve(revision: str | None = None, local: str | None = None) -> Source:
    """`main` of the public repository, or for tests another branch of it or a commit of this computer."""
    name = local or revision or BRANCH
    if not REVISION.fullmatch(name):
        raise Refused(f"'{name}' is not a branch or commit")
    if local:
        return Source(LOCAL_REPOSITORY, LOCAL_BRANCH, git("rev-parse", "--verify", f"{local}^{{commit}}"))
    git("fetch", "--quiet", "--no-tags", REPOSITORY, name)
    return Source(REPOSITORY, name, git("rev-parse", "FETCH_HEAD^{commit}"))


def read_tag(text: str) -> str:
    found = TAG_LINE.findall(text)
    if len(found) != 1:
        raise Refused(f"{TAG_FILE} has no single image tag of 12 characters")
    return str(found[0])


def tag_at(commit: str) -> str:
    return read_tag(git("show", f"{commit}:{TAG_FILE}"))
