"""Commands of `scripts/cluster.sh argocd` (SHOP-087)."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from cluster_proofs.core import REPO, Report, Target

from . import admission, applications, deployed, images, install, own, proofs, unblock, verify, web
from .source import TAG_FILE, Refused, read_tag, resolve, tag_at


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(prog="scripts/cluster.sh argocd", description="Argo CD and GitOps, docs/GITOPS.md")
    main.add_argument("--cluster", required=True, help=argparse.SUPPRESS)
    main.add_argument("--port", type=int, required=True, help=argparse.SUPPRESS)
    main.add_argument("--state", type=Path, required=True, help=argparse.SUPPRESS)
    commands = main.add_subparsers(dest="command", required=True)
    for name, text in (("install", "install or update Argo CD and deploy; without options it follows main"),
                       ("tag", "show the image tag that the source asks for"),
                       ("verify", "exit 1 unless the cluster runs exactly what Git says"),
                       ("sync", "start a sync by hand, after a failed one; also removes additions by hand")):  # fmt: skip
        command = commands.add_parser(name, help=text)
        source = command.add_mutually_exclusive_group()
        source.add_argument("--revision", help="for a test: follow this pushed branch instead of main")
        source.add_argument("--local", metavar="REF", help="for a test: follow a commit of this computer, without pushing")
        if name == "sync":
            command.add_argument("application", choices=list(applications.APPLICATIONS))
        if name == "verify":
            command.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="repeat until it is true, after a merge")
    commands.add_parser("proofs", help="prove the limits of Argo CD in the cluster; needs a test source").add_argument(
        "--local", metavar="REF", required=True, help="the commit that is deployed now with install --local")  # fmt: skip
    promote = commands.add_parser("promote", help="build, scan and load the images of a commit, then write its tag")
    promote.add_argument("commit")
    promote.add_argument("--allow-unmerged", action="store_true", help="for a test: the commit is not on main")
    commands.add_parser("admission", help="apply the rules of the API server for Services and network policies in this checkout")
    commands.add_parser("check", help="exit 1 unless the images of the tag in this checkout are in the cluster")
    commands.add_parser("status", help="source, sync and health of both Applications, and the pods of Argo CD")
    commands.add_parser("unblock", help="end a sync that waits for a missing image, so that a revert is deployed at once")
    commands.add_parser("ui", help="web page on 127.0.0.1 until Ctrl+C").add_argument("--ui-port", type=int, default=8080)
    commands.add_parser("uninstall", help="remove Argo CD; the application and its data stay").add_argument(
        "--yes", action="store_true")  # fmt: skip
    return main


def run(target: Target, args: argparse.Namespace) -> int:
    if args.command == "tag":
        print(tag_at(resolve(args.revision, args.local).commit))
    elif args.command == "install":
        source = resolve(args.revision, args.local)
        install.check_ready(target)
        images.check_tag(target, tag_at(source.commit))
        admission.apply(target)
        print("==> Installing Argo CD")
        own.install_exactly(target, source)
        install.offer_local(target, source)
        install.wait_until_running(target)
        print(f"==> Deploying commit {source.commit[:12]}{'' if source.is_main else ' (TEST SOURCE, not main)'}")
        applications.deploy(target, source)
    elif args.command == "verify":
        source, deadline = resolve(args.revision, args.local), time.monotonic() + args.wait
        while (found := verify.problems(target, source)) and time.monotonic() < deadline:
            time.sleep(10)
        print("\n".join(f"FAIL {text}" for text in found) or "==> The cluster runs what Git says")
        return 1 if found else 0
    elif args.command == "proofs":
        report = Report()
        try:
            proofs.prove(target, resolve(None, args.local), report)
        finally:  # what was proven before an error counts too
            report.write(target.state / "proofs-argocd.json")
        print(f"{len(report.checks) - len(report.failed)} of {len(report.checks)} checks passed")
        return 1 if report.failed else 0
    elif args.command == "promote":
        tag = images.promote(target, args.commit, allow_unmerged=args.allow_unmerged)
        print(f"==> {TAG_FILE} now names {tag}. Commit it alone and open a pull request; after the merge run: "
              "scripts/cluster.sh argocd verify")  # fmt: skip
    elif args.command == "admission":
        admission.apply(target)
        print("==> The API server refuses every Service and network policy that is not approved")
        if found := admission.unapproved(target):
            print("    Existing ones that don't match yet (normal until the change of the charts is merged):", *found, sep="\n    ")
    elif args.command == "check":
        tag = read_tag((REPO / TAG_FILE).read_text(encoding="utf-8"))
        images.check_tag(target, tag)
        print(f"==> The images of {tag} are in the cluster: this tag may be merged")
    elif args.command == "status":
        for name in applications.APPLICATIONS:
            application = applications.live(target, name)
            print(f"{name}: {', '.join(applications.state(application))}; follows {applications.followed(application)}")
        print(target.kubectl("-n", applications.NAMESPACE, "get", "pods", "-o", "wide").stdout, end="")
    elif args.command == "sync":
        applications.sync(target, args.application)
        deployed.restore(target, args.application, resolve(args.revision, args.local))
    elif args.command == "unblock":
        unblock.unblock(target)
    elif args.command == "ui":
        web.serve(target, args.ui_port)
    elif args.command == "uninstall":
        if not args.yes and input("Remove Argo CD? The application keeps running. Type argocd to confirm: ") != "argocd":
            raise Refused("not confirmed; nothing removed")
        install.uninstall(target)
        print("==> Argo CD removed. The application and its data are unchanged.")
    return 0


def main() -> int:
    args = parser().parse_args()
    try:
        return run(Target(args.cluster, args.port, args.state), args)
    except (Refused, RuntimeError, EOFError) as error:
        print(f"cluster.sh argocd: {error or 'no answer; nothing changed'}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        print(f"cluster.sh argocd: {error.cmd[0]} failed with exit code {error.returncode}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
