"""Background load of the machine before and after a measured run (PRD 14.1 "recorded metadata").

Writes a JSON snapshot: load averages, host CPU count, and `docker stats` of every container that
does NOT belong to the perf project. Exit status 3 when the machine is not quiet (1-minute load
above `--max-load`, or other containers using more than `--max-foreign-cpu` percent of one core
in total), so run.sh can wait instead of measuring on a busy machine. Run with `python3 -I`.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime


def docker_stats() -> list[dict]:
    out = subprocess.run(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}"],
        capture_output=True, text=True, check=True, timeout=120,
    ).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def percent(value: str) -> float:
    return float(value.rstrip("%") or 0)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Compose project of the perf stack")
    parser.add_argument("--label", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-load", type=float, default=2.0)
    parser.add_argument("--max-foreign-cpu", type=float, default=100.0)
    args = parser.parse_args(argv)
    load = os.getloadavg()
    stats = docker_stats()
    prefixes = (f"{args.project}-", f"{args.project}_")  # this agent's stack and helper containers
    own = [s for s in stats if s["Name"].startswith(prefixes)]
    foreign = [s for s in stats if not s["Name"].startswith(prefixes)]
    foreign_cpu = sum(percent(s["CPUPerc"]) for s in foreign)
    quiet = load[0] <= args.max_load and foreign_cpu <= args.max_foreign_cpu
    snapshot = {
        "label": args.label, "time_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "cpu_count": os.cpu_count(), "load_average_1_5_15": [round(x, 2) for x in load],
        "foreign_container_count": len(foreign),
        "foreign_cpu_percent_total": round(foreign_cpu, 1),
        "foreign_busiest": sorted(
            ({"name": s["Name"], "cpu": s["CPUPerc"], "mem": s["MemUsage"]} for s in foreign),
            key=lambda s: -percent(s["cpu"]),
        )[:5],
        "own_containers": [{"name": s["Name"], "cpu": s["CPUPerc"], "mem": s["MemUsage"]} for s in own],
        "quiet": quiet, "max_load": args.max_load, "max_foreign_cpu": args.max_foreign_cpu,
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(snapshot, handle, indent=1)
    sys.stdout.write(
        f"{args.label}: load {load[0]:.2f}, other containers {foreign_cpu:.0f}% CPU, "
        f"{'quiet' if quiet else 'NOT quiet'}\n"
    )
    return 0 if quiet else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
