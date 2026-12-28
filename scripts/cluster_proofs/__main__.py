"""Installs the Helm charts in a throwaway namespace and proves them (SHOP-085, SHOP-086, SHOP-092):

scripts/cluster.sh proofs [--operations | --outages | --lifecycle] [--keep] [--seconds N]"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import deploy, lifecycle, media, migrations, network, outages, platform, recovery, resources, rotation, safeguards, security
from .browser import Customer
from .core import Report, Target
from .visitors import Visitors


def application(target: Target, report: Report, seconds: float, *, keep: bool) -> None:
    deploy.remove(target)
    resources.measure(target, report, "cluster_empty", seconds / 2)
    try:
        deploy.install(target, report)
        deploy.add_helpers(target)
        platform.prove_images(target, report)
        platform.prove_users(target, report)
        platform.prove_service_links(target, report)
        with Visitors(target) as visitors:
            network.prove(target, report, visitors)
            platform.prove_postgres(target, report)
            media.prove(target, report)
            safeguards.prove_redis(target, report)
            safeguards.prove_schema(target, report)
            safeguards.prove_body_limit(target, report, visitors)
            with ThreadPoolExecutor() as pool:  # independent of each other: other clients, accounts and processes
                groups = [pool.submit(prove, target, report) for prove in security.INDEPENDENT]
                groups.append(pool.submit(security.prove_rate_limits, target, report, visitors))
            for group in groups:
                group.result()  # raises what the proof raised
        safeguards.prove_audit(target, report)
        security.prove_secrets(target, report)  # last: also searches the logs of the proofs above
        resources.prove(target, report, seconds)
    finally:
        if not keep:
            deploy.remove(target)


def operations(target: Target, report: Report, *, keep: bool) -> None:
    """What an operator does later: rotate, repair, update, install again."""
    deploy.remove(target)
    try:
        deploy.install(target, report)
        staff = security.prove_mfa(target, report)
        customer = rotation.prove(target, report, staff)
        recovery.prove(target, report, customer, staff)
        security.prove_secrets(target, report)
        recovery.prove_interrupted_first_start(target, report)
    finally:
        if not keep:
            deploy.remove(target)


def outage(target: Target, report: Report, *, keep: bool) -> None:
    """What goes wrong without an operator: migrations, a database that is away or silent, a stuck worker."""
    deploy.remove(target)
    try:
        deploy.install(target, report)
        security.prove_mfa(target, report)
        customer = Customer(target, report)
        migrations.prove(target, report, customer)
        outages.prove(target, report, customer)
        security.prove_secrets(target, report)
    finally:
        if not keep:
            deploy.remove(target)


def main() -> int:
    parser = argparse.ArgumentParser(prog="scripts/cluster.sh proofs")
    parser.add_argument("--cluster", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, required=True, help=argparse.SUPPRESS)
    parser.add_argument("--state", type=Path, required=True, help=argparse.SUPPRESS)
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--operations", action="store_true", help="rotations, failed updates and recovery instead")
    kind.add_argument("--outages", action="store_true", help="failing migrations, database outages and a stuck worker instead")
    kind.add_argument("--lifecycle", action="store_true", help="create and delete two extra clusters instead")
    parser.add_argument("--keep", action="store_true", help="leave the proof namespaces running")
    parser.add_argument("--seconds", type=float, default=20, help="length of each memory measurement")
    args = parser.parse_args()
    target, report = Target(args.cluster, args.port, args.state), Report()
    if not args.lifecycle and not (args.state / "image-tag").is_file():
        parser.error("no images loaded: run scripts/cluster.sh images first")
    name = "proofs-lifecycle" if args.lifecycle else "proofs-operations" if args.operations else "proofs-outages" if args.outages else "proofs"
    result = args.state / f"{name}.json"
    try:
        if args.lifecycle:
            lifecycle.prove(report)
        elif args.operations:
            operations(target, report, keep=args.keep)
        elif args.outages:
            outage(target, report, keep=args.keep)
        else:
            application(target, report, args.seconds, keep=args.keep)
    finally:
        report.write(result)
    print(f"{len(report.checks) - len(report.failed)} of {len(report.checks)} checks passed; details: {result}")
    return 1 if report.failed or not report.checks else 0


if __name__ == "__main__":
    sys.exit(main())
