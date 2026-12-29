"""Commands of `scripts/cluster.sh rehearse` (SHOP-091). The plan and the results: docs/GITOPS.md section 5."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from cluster_proofs.core import Report, Target
from gitops.source import Refused, resolve

from . import bad_releases, failures, github_down, rollback, stops


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="scripts/cluster.sh rehearse", description="Failures and rollbacks while customers order")
    main.add_argument("--cluster", required=True, help=argparse.SUPPRESS)
    main.add_argument("--port", type=int, required=True, help=argparse.SUPPRESS)
    main.add_argument("--state", type=Path, required=True, help=argparse.SUPPRESS)
    commands = main.add_subparsers(dest="command", required=True)
    broken = commands.add_parser("failures", help="in a throwaway copy of the shop with its own monitoring")
    broken.add_argument("--only", action="append", choices=[*failures.FAILURES, failures.WATCHED], help="one failure; may be repeated")
    broken.add_argument("--keep", action="store_true", help="leave everything running")
    back = commands.add_parser("rollback", help="a release with a migration, and its rollback, in the deployed shop")
    back.add_argument("--old", metavar="REF", required=True, help="the commit that is deployed now with deploy --local")
    back.add_argument("--new", metavar="REF", required=True, help="the commit of the release; its images must be in the cluster")
    wrong = commands.add_parser("bad-releases", help="missing image, failed migration, worker that does not start; each is rolled back")
    wrong.add_argument("--old", metavar="REF", required=True, help="the commit that is deployed now with deploy --local")
    wrong.add_argument("--without-alerts", action="store_true", help="the monitoring does not run; the result says so")
    away = commands.add_parser("github-down", help="the way without GitHub: an older commit from this computer, and back")
    away.add_argument("--old", metavar="REF", required=True, help="the older commit; its images must be in the cluster")
    away.add_argument("--current", metavar="REF", required=True, help="the commit that is deployed now with deploy --local")
    return main


def main() -> int:
    args = parser().parse_args()
    target, report = Target(args.cluster, args.port, args.state), Report()
    stops.catch()
    try:
        if args.command == "failures":
            failures.prove(target, args.only or [], report, keep=args.keep)
        elif args.command == "bad-releases":
            bad_releases.prove(target, resolve(None, args.old), report, alerts=not args.without_alerts)
        elif args.command == "github-down":
            github_down.prove(target, resolve(None, args.old), resolve(None, args.current), report)
        else:
            rollback.prove(target, resolve(None, args.old), resolve(None, args.new).commit, report)
    except (Refused, RuntimeError, subprocess.SubprocessError) as error:
        print(f"ERROR {error}", file=sys.stderr)
        report.add("rehearsal", "ran to its end", False, str(error))
    except SystemExit:
        report.add("rehearsal", "ran to its end", False, "stopped by a signal")
        raise
    finally:  # what was proven before an error counts too
        report.write(args.state / f"rehearsal-{args.command}.json")
    print(f"{len(report.checks) - len(report.failed)} of {len(report.checks)} checks passed")
    return 1 if report.failed or not report.checks else 0


if __name__ == "__main__":
    sys.exit(main())
