"""All rules for the charts in one call. The Applications of Argo CD use other value files and add annotations; they get the
same rules by passing those."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from . import inventory, network, picture, render, rules, services, sources


def problems(
    charts: Mapping[str, Sequence[str]] = picture.USED,
    annotations: inventory.Annotations | None = None,
    folder: Path = render.HELM,
    pictures: Path = picture.PICTURES,
) -> list[str]:
    """`charts`: `eshop-data` and `eshop-app`, each with its value files in their order. `annotations`: the approved ones
    besides those of inventory.py. `folder`: where the charts are, for example another checkout."""
    found: list[str] = []
    documents: dict[str, list[render.Document]] = {}
    for name in ("eshop-data", "eshop-app"):
        chart, values = folder / name, charts[name]
        found += sources.problems(chart, values)
        found += picture.differences(chart, values, pictures)
        documents[name] = render.parse(picture.rendered(chart, *picture.arguments(chart, values)))
    data, app = documents["eshop-data"], documents["eshop-app"]
    return found + rules.problems(data, app, annotations) + network.differences(data + app) + services.differences(data + app)
