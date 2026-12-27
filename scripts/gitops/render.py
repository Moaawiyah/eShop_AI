"""The manifests of deployment/argocd as Python objects, for the static checks."""

from __future__ import annotations

import os
import re
import tempfile
from functools import lru_cache
from pathlib import Path

from chart_checks import render
from chart_checks.render import Document

from .applications import FOLDER
from .install import manifests

CACHE = Path(os.environ.get("ARGOCD_MANIFEST_CACHE") or Path(tempfile.gettempdir()) / "eshop-argocd-manifest")


def parse(text: str) -> list[Document]:
    """The reader of the chart checks, which counts documents by the comment that Helm writes."""
    parts = [part for part in re.split(r"^---$", text, flags=re.M) if re.search(r"^kind:", part, re.M)]
    return render.parse("".join(f"---\n# Source: x\n{part.strip()}\n" for part in parts))


@lru_cache
def _installation() -> str:
    return without_definitions(manifests(CACHE))


def without_definitions(text: str) -> str:
    # The definitions of Argo CD's own kinds are 95% of the text; only their names matter here.
    parts = text.split("\n---\n")
    return "\n---\n".join(p for p in parts if not re.search(r"^kind: CustomResourceDefinition$", p, re.M))


def installation() -> list[Document]:
    return parse(_installation())


def file(name: str) -> list[Document]:
    return parse((FOLDER / name).read_text(encoding="utf-8"))


def applied(application: Document, repository: Path = render.REPO) -> list[Document]:
    """The objects that Argo CD applies for this Application: its chart with exactly its values files."""
    source = application["spec"]["source"]
    chart = repository / source["path"]
    files = [part for name in source["helm"].get("valueFiles", []) for part in ("--values", str(chart / name))]
    run = render.template(chart, *files)
    if run.returncode != 0:
        raise ValueError(run.stderr)
    return render.parse(run.stdout)


def applications() -> list[Document]:
    return file("apps/eshop-data.yaml") + file("apps/eshop-app.yaml")
