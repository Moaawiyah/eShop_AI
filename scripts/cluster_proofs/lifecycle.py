"""Creates and deletes two extra clusters with scripts/cluster.sh: repeatable, idempotent, clean (SHOP-085)."""

from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .core import REPO, Report, Target, pins

PROOF = "lifecycle"
PORTS = {"eshop-lifecycle1": 30081, "eshop-lifecycle2": 30082}
LISTS = {
    "containers": ["ps", "-a", "--no-trunc", "--format", "{{.ID}} {{.Names}} {{.State}}"],
    "volumes": ["volume", "ls", "--format", "{{.Name}}"],
    "networks": ["network", "ls", "--no-trunc", "--format", "{{.ID}} {{.Name}}"],
    "images": ["image", "ls", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}"],
}


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.strip()


def inventory() -> dict[str, list[str]]:
    return {kind: sorted(docker(*command).splitlines()) for kind, command in LISTS.items()}


def changes(before: dict[str, list[str]], after: dict[str, list[str]]) -> list[str]:
    """A container that was already crashing again and again changes between `running` and `restarting` by itself.
    Only for such a container both count as the same; one that starts to crash now is a change."""
    looping = {line.removesuffix(" restarting") for line in before["containers"] if line.endswith(" restarting")}

    def comparable(line: str) -> str:
        name, _, state = line.rpartition(" ")
        return f"{name} looping" if name in looping and state in ("running", "restarting") else line

    return [line for kind in LISTS
            for line in sorted({comparable(x) for x in before[kind]} ^ {comparable(x) for x in after[kind]})]  # fmt: skip


def script(name: str, *args: str) -> tuple[int, str, float]:
    started = time.monotonic()
    environment = {**os.environ, "ESHOP_CLUSTER_NAME": name, "ESHOP_CLUSTER_PORT": str(PORTS[name])}
    run = subprocess.run(["bash", str(REPO / "scripts" / "cluster.sh"), *args], capture_output=True, text=True,
                         env=environment, stdin=subprocess.DEVNULL, check=False)  # fmt: skip
    return run.returncode, run.stdout + run.stderr, round(time.monotonic() - started, 1)


def fingerprint(target: Target) -> dict[str, object]:
    """What must be equal in two clusters made from the same files (only the ports on this computer differ)."""
    node = json.loads(target.kubectl("get", "node", target.node, "-o", "json").stdout)
    info = node["status"]["nodeInfo"]
    pods = json.loads(target.kubectl("get", "pods", "-A", "-o", "json").stdout)["items"]
    return {
        "node": docker("inspect", "--format", "{{.Config.Image}}", target.node),
        "versions": [info["kubeletVersion"], info["containerRuntimeVersion"], info["architecture"]],
        "images": sorted({c["image"] for pod in pods for c in pod["spec"]["containers"]}),
        "pod_range": node["spec"]["podCIDR"],
    }


def prove(report: Report) -> None:
    first, second = (Target(name, port, REPO / ".cluster" / name) for name, port in PORTS.items())
    for name in PORTS:
        if script(name, "down", "--yes")[0] != 0:
            raise RuntimeError(f"cannot remove an earlier {name} cluster")
    docker("pull", "--quiet", pins()["NODE_IMAGE"])  # `down` keeps images, so the first run must not count it as a rest
    before = inventory()
    with ThreadPoolExecutor() as pool:
        created = list(pool.map(lambda name: script(name, "up"), PORTS))
    times = [seconds for _, _, seconds in created]
    failed = [output[-300:] for code, output, _ in created if code != 0]
    report.add(PROOF, "one command creates a cluster", not failed, "; ".join(failed) or f"two at once: {times} s")
    report.measurements["create_two_at_once_seconds"] = times
    cluster = fingerprint(first)
    report.measurements["cluster"] = cluster
    other = fingerprint(second)
    different = [key for key in cluster if cluster[key] != other[key]]
    report.add(PROOF, "two clusters from the same files are equal", not different,
               f"different: {different}" if different else ", ".join(cluster))  # fmt: skip

    identity = ["inspect", "--format", "{{.Id}} {{.State.StartedAt}}", first.node]
    node = docker(*identity)
    first.kubectl("create", "configmap", "marker", "--from-literal=kept=yes")
    code, output, seconds = script(first.cluster, "up")
    report.add(PROOF, "running it again changes nothing",
               code == 0 and docker(*identity) == node and "nothing changed" in output, f"{seconds} s")  # fmt: skip
    docker("stop", first.node)
    code, _, seconds = script(first.cluster, "up")
    kept = first.kubectl("get", "configmap", "marker", "-o", "jsonpath={.data.kept}", check=False).stdout
    report.add(PROOF, "it restarts a stopped cluster with its data", code == 0 and kept == "yes", f"{seconds} s")
    bindings = docker("port", first.node).splitlines()
    report.add(PROOF, "all published ports are bound to 127.0.0.1",
               bool(bindings) and all("-> 127.0.0.1:" in line for line in bindings), "; ".join(bindings))  # fmt: skip

    code, output, _ = script(first.cluster, "down")
    report.add(PROOF, "deleting needs a confirmation", code != 0 and "--yes" in output and first.node in docker("ps"))
    with ThreadPoolExecutor() as pool:
        codes = [code for code, _, _ in pool.map(lambda name: script(name, "down", "--yes"), PORTS)]
    after = inventory()
    changed = changes(before, after)
    counts = ", ".join(f"{len(items)} {kind}" for kind, items in after.items())
    report.add(PROOF, "deleting leaves every other Docker resource as it was", codes == [0, 0] and not changed,
               f"changed: {changed}"[:600] if changed else counts)  # fmt: skip
    report.add(PROOF, "no local state is left", not first.state.exists() and not second.state.exists())
    report.add(PROOF, "deleting again is harmless", script(first.cluster, "down", "--yes")[0] == 0)
