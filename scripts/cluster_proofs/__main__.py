"""Runs the Batch A proofs (SHOP-085): scripts/cluster.sh proofs [--lifecycle] [--keep] [--seconds N]"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import deploy, lifecycle, network, platform, resources, safeguards, security
from .core import Report, Target


def application(target: Target, report: Report, seconds: float, *, keep: bool) -> None:
    deploy.remove(target)
    resources.measure(target, report, "cluster_empty", seconds / 2)
    try:
        values = deploy.install(target, report)
        platform.prove_images(target, report)
        platform.prove_users(target, report)
        platform.prove_service_links(target, report)
        network.prove(target, report)
        # From here on with the policies active, like the real deployment.
        platform.prove_postgres(target, report)
        safeguards.prove_schema(target, report)
        safeguards.prove_body_limit(target, report)
        with ThreadPoolExecutor() as pool:  # independent of each other: other clients, accounts and processes
            groups = [pool.submit(prove, target, report) for prove in security.INDEPENDENT]
        for group in groups:
            group.result()  # raises what the proof raised
        safeguards.prove_audit(target, report)
        security.prove_secrets(target, report, values)  # last: also searches the logs of the proofs above
        resources.prove(target, report, seconds)
    finally:
        if not keep:
            deploy.remove(target)


def main() -> int:
    parser = argparse.ArgumentParser(prog="scripts/cluster.sh proofs")
    parser.add_argument("--cluster", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--state", type=Path, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--lifecycle", action="store_true",
                        help="create and delete two extra clusters instead of testing the application")
    parser.add_argument("--keep", action="store_true", help="leave the proof namespaces running")
    parser.add_argument("--seconds", type=float, default=20, help="length of each memory measurement")
    args = parser.parse_args()
    target, report = Target(args.cluster, args.port, args.state), Report()
    if not args.lifecycle and not (args.state / "image-tag").is_file():
        parser.error("no images loaded: run scripts/cluster.sh images first")
    result = args.state / ("proofs-lifecycle.json" if args.lifecycle else "proofs.json")
    try:
        if args.lifecycle:
            lifecycle.prove(report)
        else:
            application(target, report, args.seconds, keep=args.keep)
    finally:
        report.write(result)
    print(f"{len(report.checks) - len(report.failed)} of {len(report.checks)} checks passed; details: {result}")
    return 1 if report.failed or not report.checks else 0


if __name__ == "__main__":
    sys.exit(main())
