"""Sample the load DURING a measured run: CPU of the perf containers, of other containers, and of
host processes outside the Docker VM. A run during which other work was active is marked in the
summary written on SIGTERM. Run with `python3 -I`; stop it with `kill`.

Columns of the CSV: epoch seconds, perf containers %, other containers %, host non-VM processes %
(percent of one core each; the machine has `cpu_count` cores).
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time

STOP = False


def stop(*_: object) -> None:
    global STOP
    STOP = True


def percent(value: str) -> float:
    return float(value.rstrip("%") or 0)


def docker_cpu(prefixes: tuple[str, ...]) -> tuple[float, float]:
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}"],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    own = foreign = 0.0
    for line in out.splitlines():
        name, _, cpu = line.partition(" ")
        if name.startswith(prefixes):
            own += percent(cpu)
        else:
            foreign += percent(cpu)
    return own, foreign


def host_cpu() -> float:
    out = subprocess.run(["ps", "-Ao", "pcpu,comm"], capture_output=True, text=True, timeout=30, check=False).stdout
    total = 0.0
    for line in out.splitlines()[1:]:
        value, _, command = line.strip().partition(" ")
        if "Virtualization.VirtualMachine" not in command and "com.docker" not in command:
            total += float(value or 0)
    return total


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--interval", type=float, default=10.0)
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, stop)
    prefixes = (f"{args.project}-", f"{args.project}_")
    rows: list[tuple[int, float, float, float]] = []
    with open(args.csv, "w", encoding="utf-8") as handle:
        while not STOP:
            own, foreign = docker_cpu(prefixes)
            row = (int(time.time()), own, foreign, host_cpu())
            rows.append(row)
            handle.write(",".join(f"{v:.1f}" for v in row) + "\n")
            handle.flush()
            deadline = time.time() + args.interval
            while not STOP and time.time() < deadline:
                time.sleep(0.5)
    if rows:
        foreign = [r[2] for r in rows]
        host = [r[3] for r in rows]
        summary = {"samples": len(rows), "cpu_count": os.cpu_count(),
                   "perf_containers_cpu_mean": sum(r[1] for r in rows) / len(rows),
                   "other_containers_cpu_mean": sum(foreign) / len(foreign), "other_containers_cpu_max": max(foreign),
                   "host_non_vm_cpu_mean": sum(host) / len(host), "host_non_vm_cpu_max": max(host)}
        with open(args.summary, "w", encoding="utf-8") as out:
            json.dump(summary, out, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
