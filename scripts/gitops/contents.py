"""Compares an object of the cluster with the same one in Git, field by field, and sets it back. Shared by own.py (Argo CD itself)
and deployed.py (the shop)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from cluster_proofs.core import Target

Object = dict[str, Any]
ADDRESSES = ("clusterIP", "clusterIPs")


def content(item: Object) -> Object:
    """Everything that decides: the whole object without its description, its state and the address that a Service was given."""
    found = {key: value for key, value in item.items() if key not in ("apiVersion", "kind", "metadata", "status")}
    if item["kind"] == "Service" and item["spec"].get("clusterIP") != "None":
        found["spec"] = {key: value for key, value in item["spec"].items() if key not in ADDRESSES}
    return found


def named(documents: Iterable[Object]) -> dict[str, Object]:
    return {f"{d['kind']}/{d['metadata']['name']}": d for d in documents}


def set_back(target: Target, space: str, name: str, live: Object, wanted: Object) -> None:
    """The object gets exactly the content that Git gives it. `apply` would keep what somebody added."""
    new = content(wanted)
    if name.startswith("Service/"):
        new["spec"] = new["spec"] | {key: live["spec"][key] for key in ADDRESSES if key in live["spec"]}
    change = [{"op": "remove", "path": f"/{key}"} for key in content(live).keys() - new.keys()]
    change += [{"op": "add", "path": f"/{key}", "value": value} for key, value in new.items()]
    target.kubectl("-n", space, "patch", name.lower(), "--type=json", "-p", json.dumps(change))
    print(f"    {name} in {space}: a change by hand was undone")
