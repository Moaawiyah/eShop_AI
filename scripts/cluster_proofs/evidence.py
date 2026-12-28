"""What the cluster looked like right after a request failed, so that the cause is found and not guessed.

A read without any answer could be a lost DNS packet, a lost connection packet or a connection to a pod that is gone.
The node still knows all three some seconds later: it remembers an unanswered DNS packet for 30 s and a connection longer."""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from .core import COMPONENT, NAMESPACE, Report, Target

MOST, PAUSE = 5, 5.0  # cases per phase, and seconds between two: one fault fails many requests at once
LINES = 80
FIELDS = ("timestamp", "level", "event", "correlation_id", "endpoint", "status", "exc_type", "code", "timed_out", "repeated")
DNS_NUMBERS = re.compile(r"^coredns_(dns_responses_total|panics_total|forward_healthcheck_broken_total|cache_misses_total)")
NODE = {
    "connections_to_the_backend": "conntrack -L -p tcp --dport 8000 2>/dev/null",
    "unanswered_dns": "conntrack -L -p udp --dport 53 2>/dev/null | grep UNREPLIED",
    "unanswered_connections": "conntrack -L -p tcp 2>/dev/null | grep -E 'SYN_SENT|UNREPLIED'",
    "queue_of_the_policy_agent": "cat /proc/net/netfilter/nfnetlink_queue",  # columns 6 and 7: dropped packets
}


def failed_reads(text: str) -> list[dict[str, Any]]:
    """The frontend's lines about failed or repeated reads and errors, only with the fields named above."""
    found = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and (entry.get("level") != "INFO" or entry.get("event") == "backend read repeated"):
            found.append({name: entry[name] for name in FIELDS if entry.get(name) is not None})
    return found[-LINES:]


class Evidence:
    def __init__(self, target: Target, report: Report, phase: str) -> None:
        self.target, self.phase = target, phase
        self.cases: list[dict[str, Any]] = report.measurements.setdefault("evidence", [])
        self.lock, self.taken, self.last = threading.Lock(), 0, float("-inf")

    def take(self, result: str, request_id: str = "") -> None:
        """Never raises: a proof must report its failure even if this one cannot be looked at."""
        with self.lock:
            if self.taken >= MOST or time.monotonic() - self.last < PAUSE:
                return
            self.taken, self.last = self.taken + 1, time.monotonic()
        case: dict[str, Any] = {"phase": self.phase, "result": result, "request_id": request_id,
                                "at": time.strftime("%H:%M:%SZ", time.gmtime())}  # fmt: skip
        self.cases.append(case)
        for part in (self._node, self._pods, self._logs, self._dns):
            try:
                part(case)
            except Exception as error:
                case[part.__name__] = f"not available: {type(error).__name__}"

    def _node(self, case: dict[str, Any]) -> None:
        """First, because these entries expire."""
        for name, command in NODE.items():
            case[name] = self.target.node_exec("sh", "-c", f"{command} || true").splitlines()[:LINES]

    def _pods(self, case: dict[str, Any]) -> None:
        case["pods"] = [{"name": pod["metadata"]["name"], "ip": pod["status"].get("podIP"), "phase": pod["status"]["phase"],
                         "stopping_since": pod["metadata"].get("deletionTimestamp")}
                        for pod in self.target.get("pods", "-l", f"{COMPONENT} in (backend,frontend)")["items"]]  # fmt: skip
        slices = self.target.get("endpointslices", "-l", "kubernetes.io/service-name=backend")["items"]
        case["service"] = [{"addresses": end["addresses"], **end["conditions"]} for item in slices for end in item["endpoints"] or []]

    def _logs(self, case: dict[str, Any]) -> None:
        text = self.target.kubectl("-n", NAMESPACE, "logs", "-l", f"{COMPONENT}=frontend", "--tail=-1", "--since=20s").stdout
        case["frontend_log"] = failed_reads(text)

    def _dns(self, case: dict[str, Any]) -> None:
        case["dns"] = []
        for pod in self.target.get("pods", "-l", "k8s-app=kube-dns", namespace="kube-system")["items"]:
            name, status = pod["metadata"]["name"], pod["status"]["containerStatuses"][0]
            numbers = self.target.kubectl("get", "--raw", f"/api/v1/namespaces/kube-system/pods/{name}:9153/proxy/metrics").stdout
            log = self.target.kubectl("-n", "kube-system", "logs", name, "--since=60s", "--tail=20").stdout
            case["dns"].append({"name": name, "ip": pod["status"].get("podIP"), "ready": status["ready"],
                                "restarts": status["restartCount"], "log": log.splitlines(),
                                "numbers": [line for line in numbers.splitlines() if DNS_NUMBERS.match(line)]})  # fmt: skip
