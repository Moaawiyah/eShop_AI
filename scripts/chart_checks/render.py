"""Renders the charts with Helm and reads the result as Python objects. Standard library only: Helm itself
converts its YAML to JSON (a throwaway chart with `fromYaml` and `toJson`), so both use the same parser."""

from __future__ import annotations

import json
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
HELM = REPO / "deployment" / "helm"
K8S = REPO / "deployment" / "kubernetes"
TAG = "0123456789ab"
Document = dict[str, Any]

LOCAL: dict[str, tuple[str, ...]] = {
    "eshop-data": (),
    "eshop-app": ("--values", str(HELM / "eshop-app" / "values-local.yaml"), "--values", str(HELM / "eshop-app" / "values-image.yaml")),
}
# Shows that nothing local is built into the templates; not a deployment that exists.
CLOUD = ("--set-string", f"image.tag={TAG}", "--set", "environment=staging,publicOrigin=https://shop.example.test,"
         "image.registry=registry.example.test/eshop,network.podCidr=10.0.64.0/18,"
         "hosts.postgres=db.example.test,hosts.redis=cache.example.test")  # fmt: skip
CONVERTER = r"""{{- range splitList "\n---\n" (.Files.Get "in.yaml") }}{{ with fromYaml . }}
---
{{ toJson . }}
{{ end }}{{ end }}"""


def pins() -> dict[str, str]:
    lines = (K8S / "versions.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def template(chart: str | Path, *args: str) -> subprocess.CompletedProcess[str]:
    """`helm template` for the pinned Kubernetes version, in the namespace of the application."""
    path = chart if isinstance(chart, Path) else HELM / chart
    return subprocess.run(
        ["helm", "template", path.name, str(path), "--namespace", "eshop",
         "--kube-version", pins()["KUBERNETES_VERSION"], *args],
        capture_output=True, text=True, check=False, timeout=60,
    )  # fmt: skip


def parse(rendered: str) -> list[Document]:
    with tempfile.TemporaryDirectory() as folder:
        chart = Path(folder) / "convert"
        (chart / "templates").mkdir(parents=True)
        (chart / "Chart.yaml").write_text("apiVersion: v2\nname: convert\nversion: 0.0.0\n", encoding="utf-8")
        (chart / "templates" / "all.yaml").write_text(CONVERTER, encoding="utf-8")
        (chart / "in.yaml").write_text("\n" + rendered, encoding="utf-8")
        run = subprocess.run(["helm", "template", "x", str(chart)], capture_output=True, text=True, check=True)
    documents = [json.loads(line) for line in run.stdout.splitlines() if line.startswith("{")]
    if any("Error" in document for document in documents) or len(documents) != rendered.count("# Source: "):
        raise ValueError("the rendered chart could not be read completely")
    return documents


@lru_cache
def _local(chart: str) -> str:
    run = template(chart, *LOCAL[chart])
    if run.returncode != 0:
        raise ValueError(run.stderr)
    return run.stdout


def local(chart: str) -> list[Document]:
    """A fresh copy of the chart as the local cluster gets it."""
    return parse(_local(chart))


def require_complete(missing: list[str]) -> None:
    """One clear message instead of an error in every test that looks for the workload."""
    if missing:
        raise AssertionError("; ".join(missing))
