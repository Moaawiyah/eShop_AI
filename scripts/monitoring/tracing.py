"""Traces on and off (ADR-0028): Collector and Jaeger, and the switch `tracing.enabled` of the application."""

from __future__ import annotations

import json
from typing import Any

from cluster_proofs.core import Target
from gitops import applications
from gitops.source import Refused

from . import stack
from .manifests import NAMESPACE, PART

SWITCH = "tracing.enabled"
BY_HAND = (
    "The application has to be switched too: scripts/cluster.sh argocd install must have run (then this command does it), "
    "or use Helm with --set tracing.enabled={value}"
)


def parameters(application: dict[str, Any], *, on: bool) -> list[dict[str, Any]]:
    """The Helm parameters of the Application with only this switch changed."""
    others = [p for p in application["spec"]["source"].get("helm", {}).get("parameters", []) if p["name"] != SWITCH]
    return others + ([{"name": SWITCH, "value": "true"}] if on else [])


def switch_application(target: Target, *, on: bool) -> bool:
    """Through the operator's rights on the Application; Argo CD then changes the pods with the rights it has. Until `off`,
    `argocd verify` reports the difference to Git, which is true."""
    installed = target.kubectl("get", "crd", "applications.argoproj.io", "--ignore-not-found", "-o", "name").stdout
    if not installed or not applications.exists(target, "eshop-app"):
        return False
    wanted = parameters(applications.live(target, "eshop-app"), on=on)
    patch = json.dumps({"spec": {"source": {"helm": {"parameters": wanted}}}})
    target.kubectl("-n", applications.NAMESPACE, "patch", "application", "eshop-app", "--type=merge", "-p", patch)
    applications.refresh(target, "eshop-app")
    applications.wait_for(target, "eshop-app", applications.APPLICATIONS["eshop-app"])
    return True


def on(target: Target) -> str:
    if not stack.exists(target, "prometheus"):
        raise Refused("the monitoring is not installed: scripts/cluster.sh monitoring up")
    stack.apply(target, tracing=True)
    return "" if switch_application(target, on=True) else BY_HAND.format(value="true")


def off(target: Target) -> str:
    """The application first, so that it never sends into nothing."""
    switched = switch_application(target, on=False)
    names = [f"{kind}/{name}" for name in stack.TRACING for kind in ("deployment", "service")]
    target.kubectl("-n", NAMESPACE, "delete", *names, "--ignore-not-found")
    policies = [item["metadata"]["name"] for item in target.get("networkpolicies", "-l", PART, namespace=NAMESPACE)["items"]]
    for name in policies:
        if any(part in name for part in stack.TRACING):
            target.kubectl("-n", NAMESPACE, "delete", "networkpolicy", name)
    for item in target.get("configmaps", "-l", PART, namespace=NAMESPACE)["items"]:
        if item["metadata"]["name"].startswith(stack.TRACING):
            target.kubectl("-n", NAMESPACE, "delete", "configmap", item["metadata"]["name"])
    return "" if switched else BY_HAND.format(value="false")
