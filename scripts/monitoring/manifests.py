"""The manifests of monitoring/ as text for kubectl and as Python objects for the checks. kubectl builds them; no cluster is
asked and nothing is downloaded."""

from __future__ import annotations

import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from chart_checks import render
from chart_checks.render import REPO, Document

FOLDER = REPO / "monitoring"
NAMESPACE = "monitoring"
APPLICATION = "eshop"
PART = "app.kubernetes.io/part-of=eshop-monitoring"


@lru_cache
def _built(folder: Path) -> str:
    run = subprocess.run(["kubectl", "kustomize", str(folder)], capture_output=True, text=True, check=False, timeout=60)
    if run.returncode != 0:
        raise ValueError(run.stderr.strip())
    return run.stdout


def text(*, tracing: bool = False, application: str = APPLICATION) -> str:
    """`application`: the namespace of the shop; another one only for the live proofs."""
    built = _built(FOLDER / "tracing" if tracing else FOLDER)
    if application == APPLICATION:
        return built
    for before, after in ((rf"\.{APPLICATION}\.svc\.cluster\.local", f".{application}.svc.cluster.local"),
                          (rf"namespace: {APPLICATION}$", f"namespace: {application}"),
                          (rf"kubernetes\.io/metadata\.name: {APPLICATION}$", f"kubernetes.io/metadata.name: {application}"),
                          (rf"--namespaces={APPLICATION},", f"--namespaces={application},")):  # fmt: skip
        built, count = re.subn(before, after, built, flags=re.M)
        if not count and not tracing:
            raise ValueError(f"nothing to replace for {before}")
    return built


def parse(content: str) -> list[Document]:
    """The reader of the chart checks, which counts documents by the comment that Helm writes."""
    parts = [part for part in re.split(r"^---$", content, flags=re.M) if part.strip()]
    return render.parse("".join(f"---\n# Source: x\n{part.strip()}\n" for part in parts))


def documents(*, tracing: bool = False, application: str = APPLICATION) -> list[Document]:
    return parse(text(tracing=tracing, application=application))


def config(path: str) -> Any:
    """One YAML file of monitoring/, read by the same parser."""
    return parse((FOLDER / path).read_text(encoding="utf-8"))[0]
