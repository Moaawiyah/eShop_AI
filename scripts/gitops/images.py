"""The images of a commit: are they in the node, and may the tag in Git name them?"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from cluster_proofs.core import REPO, Target

from .source import BRANCH, REPOSITORY, TAG_FILE, TAG_LINE, Refused, git, read_tag

COMPONENTS = ("backend", "frontend")


def references(tag: str) -> list[str]:
    return [f"eshop-local/{component}:{tag}" for component in COMPONENTS]


def in_node(target: Target, reference: str) -> set[str]:
    """Every digest under which the node knows this image; empty when it is not there."""
    try:
        status: dict[str, Any] = json.loads(target.node_exec("crictl", "inspecti", "-o", "json", reference))["status"]
    except subprocess.CalledProcessError:
        return set()
    names = [status.get("id", ""), *status.get("repoDigests", [])]
    return {name.rsplit("@", 1)[-1] for name in names if name}


def require(target: Target, references: list[str], hint: str) -> None:
    """Kubernetes never pulls these images, so a missing one would stop the new version."""
    if missing := [reference for reference in references if not in_node(target, reference)]:
        raise Refused(f"not in the cluster: {', '.join(missing)}. {hint}")


def check_tag(target: Target, tag: str) -> None:
    require(target, references(tag), f"Load them first: scripts/cluster.sh images {tag}")


def promote(target: Target, commit: str, *, allow_unmerged: bool, file: Path = REPO / TAG_FILE) -> str:
    """Builds, scans and loads the images of `commit`, checks them in the node and only then writes the tag."""
    full = git("rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}")
    if not allow_unmerged:
        git("fetch", "--quiet", "--no-tags", REPOSITORY, BRANCH)
        if git("merge-base", full, "FETCH_HEAD") != full:
            raise Refused(f"{commit} is not on {BRANCH}, so nobody reviewed it. For a test: --allow-unmerged")
    text = file.read_text(encoding="utf-8")
    read_tag(text)  # before the long build
    tag = full[:12]
    subprocess.run([str(REPO / "scripts" / "cluster.sh"), "images", tag], check=True)
    check_tag(target, tag)
    file.write_text(TAG_LINE.sub(f'  tag: "{tag}"', text), encoding="utf-8")
    return tag
