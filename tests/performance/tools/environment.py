"""Record the PE-1 metadata of a measurement session (PRD 14.1 "recorded metadata").

Hardware, Docker VM size, container limits actually applied, image ids, tool versions, commit SHA,
dataset seed and version, and the row counts of the performance database. Run with `python3 -I`.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime


def run(*command: str) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    return result.stdout.strip()


def container_limits(project: str) -> dict[str, dict]:
    limits = {}
    for service in ("backend", "worker", "postgres", "redis", "frontend"):
        name = f"{project}-{service}-1"
        raw = run("docker", "inspect", name, "--format",
                  "{{.HostConfig.NanoCpus}}|{{.HostConfig.Memory}}|{{.Config.Image}}|{{.Image}}")
        nano, memory, image, image_id = (raw.split("|") + ["", "", "", ""])[:4]
        limits[service] = {
            "vcpu": int(nano) / 1e9 if nano.isdigit() else None,
            "memory_bytes": int(memory) if memory.isdigit() else None,
            "image": image, "image_id": image_id[:19],
        }
    return limits


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--k6-image", required=True)
    parser.add_argument("--seed", default="20261201")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    counts = run("docker", "exec", f"{args.project}-postgres-1", "psql", "-U", "postgres", "-d", "eshop_perf",
                 "-Atc", "select (select count(*) from products), (select count(*) from users), "
                 "(select count(*) from orders), (select count(*) from order_items)").split("|")
    info = {
        "recorded_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": run("git", "-C", args.root, "rev-parse", "HEAD"),
        "git_dirty": bool(run("git", "-C", args.root, "status", "--porcelain")),
        "hardware": {
            "model": run("sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
            "logical_cpus": os.cpu_count(), "memory_bytes": int(run("sysctl", "-n", "hw.memsize") or 0),
            "os": f"{platform.system()} {platform.release()}",
        },
        "docker": {"version": run("docker", "version", "--format", "{{.Server.Version}}"),
                   "vm_cpus": run("docker", "info", "--format", "{{.NCPU}}"),
                   "vm_memory_bytes": run("docker", "info", "--format", "{{.MemTotal}}")},
        "container_limits": container_limits(args.project),
        "dataset": {"version": "perf-v1", "seed": args.seed, "database": "eshop_perf",
                    "products": counts[0] if len(counts) > 3 else None,
                    "users_incl_admin": counts[1] if len(counts) > 3 else None,
                    "orders": counts[2] if len(counts) > 3 else None,
                    "order_items": counts[3] if len(counts) > 3 else None},
        "tools": {"k6_image": args.k6_image, "node": run("node", "--version"),
                  "chrome": run("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "--version")},
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(info, handle, indent=1)
    sys.stdout.write(f"environment recorded in {args.output}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
