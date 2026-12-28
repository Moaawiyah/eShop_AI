"""The committed picture of everything the charts put into the cluster (tests/charts/pictures). Any difference to what Helm
renders now fails, so each change of the cluster's content is visible in its pull request.

scripts/check_charts.sh --update-pictures     (then look at `git diff tests/charts/pictures`)"""

from __future__ import annotations

import difflib
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

from . import render

PICTURES = render.REPO / "tests" / "charts" / "pictures"
USED: dict[str, tuple[str, ...]] = {"eshop-data": (), "eshop-app": ("values-local.yaml", "values-image.yaml")}
# Chart -> its value files, as in deployment/argocd/apps; tests/argocd compares them.
BUILD = re.compile(r'^( +image: "[^"\s]+/(?:backend|frontend)):(?:[0-9a-f]{12}|[0-9a-f]{40})"$', re.M)
# Picture -> the values that differ from the usual ones. Traces are off, until `cluster.sh monitoring tracing on`.
LOOKS: dict[str, dict[str, tuple[str, ...]]] = {
    "eshop-data": {"eshop-data": ()},
    "eshop-app": {"eshop-app": (), "eshop-app-tracing": ("--set", "tracing.enabled=true")},
}
OTHER_TAG = "fedcba987654"
# What a cluster with Argo CD and monitoring tells Helm. Without a cluster Helm knows only the kinds of Kubernetes.
CLUSTER = ("argoproj.io/v1alpha1", "argoproj.io/v1alpha1/Application", "monitoring.coreos.com/v1", "example.test/v1")
VARIANTS: dict[str, tuple[str, ...]] = {
    "install": (),
    "upgrade": ("--is-upgrade",),
    "install as Argo CD renders": ("--include-crds", "--api-versions", ",".join(CLUSTER)),
    "upgrade as Argo CD renders": ("--include-crds", "--is-upgrade", "--api-versions", ",".join(CLUSTER)),
}


def arguments(chart: Path, values: Sequence[str]) -> list[str]:
    """The value files, and a commit for the images if none of them names one."""
    files = [part for name in values for part in ("--values", str(chart / name))]
    tagged = chart.name == "eshop-data" or any(re.search(r"^ +tag:", (chart / name).read_text(encoding="utf-8"), re.M) for name in values)
    return files if tagged else [*files, "--set-string", f"image.tag={render.TAG}"]


def rendered(chart: Path, *args: str) -> str:
    run = render.template(chart, *args)
    if run.returncode != 0:
        raise ValueError(run.stderr)
    return run.stdout


def without_commit(text: str) -> str:
    return BUILD.sub(r'\1:@COMMIT@"', text)


def variants(chart: Path, values: Sequence[str], look: Sequence[str] = ()) -> Iterator[tuple[str, str]]:
    args = [*arguments(chart, values), *look]
    for name, more in VARIANTS.items():
        yield name, without_commit(rendered(chart, *args, *more))
    if chart.name != "eshop-data":  # nothing but the images may depend on the commit
        yield "another commit", without_commit(rendered(chart, *args, "--set-string", f"image.tag={OTHER_TAG}"))


def differences(chart: Path, values: Sequence[str], pictures: Path = PICTURES) -> list[str]:
    for picture, look in LOOKS[chart.name].items():
        path = pictures / f"{picture}.yaml"
        wanted = path.read_text(encoding="utf-8") if path.is_file() else ""
        for name, text in variants(chart, values, look):
            if text != wanted:
                lines = difflib.unified_diff(wanted.splitlines(), text.splitlines(), f"committed/{path.name}", f"rendered now ({name})", lineterm="")
                return [f"{chart.name}: differs from its picture. If that is intended: scripts/check_charts.sh --update-pictures\n"
                        + "\n".join(lines)]  # fmt: skip
    return []


def update(charts: Mapping[str, Sequence[str]] = USED, folder: Path = render.HELM, pictures: Path = PICTURES) -> None:
    pictures.mkdir(exist_ok=True)
    for name, values in charts.items():
        chart = folder / name
        for picture, look in LOOKS[name].items():
            (pictures / f"{picture}.yaml").write_text(without_commit(rendered(chart, *arguments(chart, values), *look)), encoding="utf-8")


if __name__ == "__main__":
    update()
    print("Updated: look at `git diff tests/charts/pictures`, then run scripts/check_charts.sh", file=sys.stderr)
