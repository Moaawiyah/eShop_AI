"""Writes the manifests and the JSON schemas of Argo CD's own kinds for kubeconform (scripts/check_argocd.sh).

    python3 -m gitops.schemas <manifests-dir> <schemas-dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .applications import FOLDER
from .install import manifests
from .render import CACHE, parse


def strict(schema: Any) -> Any:
    """Kubernetes drops an unknown field with a warning at most; here it is an error."""
    if isinstance(schema, list):
        return [strict(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {key: strict(value) for key, value in schema.items()}
    if isinstance(schema.get("properties"), dict) and not schema.get("x-kubernetes-preserve-unknown-fields"):
        result.setdefault("additionalProperties", False)
    return result


def main() -> None:
    objects, schemas = Path(sys.argv[1]), Path(sys.argv[2])
    text = manifests(CACHE)
    (objects / "install.yaml").write_text(text, encoding="utf-8")
    for name in ("projects", "local-source", "apps/eshop-data", "apps/eshop-app"):
        content = (FOLDER / f"{name}.yaml").read_text(encoding="utf-8")
        (objects / f"{Path(name).name}.yaml").write_text(content, encoding="utf-8")
    for definition in (d for d in parse(text) if d["kind"] == "CustomResourceDefinition"):
        for version in definition["spec"]["versions"]:
            schema = strict(version["schema"]["openAPIV3Schema"])
            schema["properties"]["metadata"] = {"type": "object"}
            name = f"{definition['spec']['names']['kind']}_{version['name']}.json".lower()
            (schemas / name).write_text(json.dumps(schema), encoding="utf-8")


if __name__ == "__main__":
    main()
