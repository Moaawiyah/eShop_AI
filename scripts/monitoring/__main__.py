"""Commands of `scripts/cluster.sh monitoring` (SHOP-089). `up` and `tracing on` get their images from cluster.sh first."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from cluster_proofs.core import Target
from gitops.source import Refused

from . import metrics_strangers, proofs, stack, tracing, web
from .manifests import NAMESPACE


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="scripts/cluster.sh monitoring", description="Prometheus, Alertmanager and Grafana, docs/MONITORING.md")
    main.add_argument("--cluster", required=True, help=argparse.SUPPRESS)
    main.add_argument("--port", type=int, required=True, help=argparse.SUPPRESS)
    main.add_argument("--state", type=Path, required=True, help=argparse.SUPPRESS)
    commands = main.add_subparsers(dest="command", required=True)
    commands.add_parser("up", help="install or update the monitoring; safe to repeat")
    commands.add_parser("status", help="pods and firing alerts; exit 1 when alerting does not work")
    commands.add_parser("ui", help="web pages on 127.0.0.1 until Ctrl+C")
    commands.add_parser("tracing", help="traces of the application (off by default)").add_argument("state_wanted", choices=["on", "off"], metavar="on|off")
    prove = commands.add_parser("proofs", help="cause every problem in a throwaway copy of the shop and wait for alert, mail and recovery")
    prove.add_argument("--only", action="append", choices=sorted(proofs.NAMES), help="one proof; may be repeated")
    prove.add_argument("--services", action="store_true", help="only the three metrics Services, in the real shop: rights, connections, numbers")
    prove.add_argument("--keep", action="store_true", help="leave everything running")
    commands.add_parser("down", help="remove the monitoring and its data; the shop stays").add_argument("--yes", action="store_true")
    return main


def run(target: Target, args: argparse.Namespace) -> int:
    if args.command == "up":
        stack.up(target)
        print("==> Monitoring is ready. Pages: scripts/cluster.sh monitoring ui")
    elif args.command == "status":
        print(target.kubectl("-n", NAMESPACE, "get", "pods", "-o", "wide", check=False).stdout, end="")
        left = [f"an interrupted proof left {text}: monitoring down removes it" for text in metrics_strangers.leftovers(target)]
        found = stack.problems(target) + left
        print("\n".join(f"FAIL {text}" for text in found) or "==> Alerting works")
        print("\n".join(stack.describe(target)) or "==> No alert fires")
        return 1 if found else 0
    elif args.command == "ui":
        web.serve(target)
    elif args.command == "tracing":
        note = tracing.on(target) if args.state_wanted == "on" else tracing.off(target)
        print(f"==> Tracing is {args.state_wanted}{'. ' + note if note else ''}")
    elif args.command == "proofs":
        if args.services and (args.only or args.keep):
            raise Refused("--services runs alone")
        report = proofs.prove_services(target) if args.services else proofs.prove(target, args.only or [], keep=args.keep)
        report.write(target.state / f"proofs-monitoring{'-services' if args.services else ''}.json")
        print(f"{len(report.checks) - len(report.failed)} of {len(report.checks)} checks passed")
        return 1 if report.failed or not report.checks else 0
    elif args.command == "down":
        if not args.yes and input("Remove the monitoring and its data? Type monitoring to confirm: ") != "monitoring":
            raise Refused("not confirmed; nothing removed")
        try:
            metrics_strangers.remove(target)
        finally:
            stack.down(target)
        print("==> Monitoring removed. The shop is unchanged.")
    return 0


def main() -> int:
    args = parser().parse_args()
    try:
        return run(Target(args.cluster, args.port, args.state), args)
    except (Refused, RuntimeError, EOFError) as error:
        print(f"cluster.sh monitoring: {error or 'no answer; nothing changed'}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"cluster.sh monitoring: {error.cmd[0]} failed with exit code {error.returncode}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
