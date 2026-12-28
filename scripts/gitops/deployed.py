"""Do the objects of the shop have exactly the content that Git gives them? Argo CD compares only the fields that Git names: it
neither notices nor removes an addition inside an object, such as another container. `restore` does, the rest only reads."""

from __future__ import annotations

import copy
import io
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path

from chart_checks import render
from chart_checks.sources import link_problems
from cluster_proofs.core import REPO, Target

from . import applications
from .contents import Object, content, named, set_back
from .foreign import pod_problems
from .rules_access import NETWORK
from .source import Refused, Source, checked

SPACE = "eshop"
KINDS = {"ConfigMap": "configmaps", "Service": "services", "NetworkPolicy": f"networkpolicies.{NETWORK}",
         "Deployment": "deployments.apps", "StatefulSet": "statefulsets.apps"}  # fmt: skip
STARTS_PODS = ("Deployment/", "StatefulSet/", "Job/")
RESTARTED = "kubectl.kubernetes.io/restartedAt"  # `cluster.sh secrets --rotate` restarts the pods; not a change of the shop


def archive(commit: str) -> bytes:
    run = subprocess.run(["git", "archive", "--format=tar", "--end-of-options", checked(commit), "deployment/helm", "deployment/docker"],
                         cwd=REPO, capture_output=True, check=False)  # fmt: skip
    if run.returncode != 0:
        raise Refused(f"commit {commit[:12]} is not in this repository, so the cluster cannot be compared with it: git fetch")
    return run.stdout


def unpack(data: bytes, folder: str, chart: Path) -> None:
    """Nobody may have reviewed this commit. No file or link leads out of the folder, and the chart has only the links that CI allows:
    Helm would read a file of this computer through any other, and it would land in the cluster."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(folder, filter="data")
    except tarfile.TarError as error:
        raise Refused(f"the chart leads out of its folder: {error}") from None
    if found := link_problems(chart):
        raise Refused("; ".join(found[:3]))


def rendered(name: str, source: Source) -> list[Object]:
    """The chart of that commit, with the value files that the Application of this checkout names."""
    values = applications.wanted(name, source)["spec"]["source"]["helm"].get("valueFiles", [])
    with tempfile.TemporaryDirectory() as folder:
        chart = Path(folder) / "deployment" / "helm" / name
        unpack(archive(source.commit), folder, chart)
        run = render.template(chart, *(part for file in values for part in ("--values", str(chart / file))))
    if run.returncode != 0:
        raise Refused(f"{name}: Helm cannot render commit {source.commit[:12]}: {run.stderr.strip()[-300:]}")
    return render.parse(run.stdout)


def completed(target: Target, items: list[Object]) -> tuple[dict[str, Object], str]:
    """The objects of Git as this API server would store them in place of the existing ones, with all its defaults, and what it
    refused. Under their real names: the rules of the API server allow no others."""
    text = json.dumps({"apiVersion": "v1", "kind": "List", "items": items})
    run = target.kubectl("-n", SPACE, "replace", "--dry-run=server", "-f", "-", "-o", "json", stdin=text, check=False)
    found = named(applications.objects(run.stdout))
    return {key: found[key] for key in named(items) if key in found}, run.stderr.strip()


def plain(item: Object) -> Object:
    item = copy.deepcopy(item)
    template = item.get("spec", {}).get("template", {}).get("metadata", {})
    if template.get("annotations", {}).pop(RESTARTED, None) and not template["annotations"]:
        del template["annotations"]
    return content(item)


def compared(target: Target, name: str, source: Source) -> tuple[dict[str, tuple[Object, Object]], list[str]]:
    """The objects of one Application that differ, live and in Git, and those that cannot be compared."""
    items = [d for d in rendered(name, source) if d["kind"] in KINDS]
    live = named(applications.objects(target.kubectl("-n", SPACE, "get", ",".join(KINDS.values()), "-o", "json").stdout))
    wanted, refused = completed(target, [item for key, item in named(items).items() if key in live])
    problems = [f"{key} in {SPACE}: missing" for key in named(items) if key not in live]
    problems += [f"{key} in {SPACE}: cannot be compared with Git: {refused[-300:]}" for key in named(items) if key in live and key not in wanted]
    return {key: (live[key], item) for key, item in wanted.items() if plain(live[key]) != plain(item)}, problems


def problems(target: Target, source: Source) -> list[str]:
    found: list[str] = []
    known: set[str] = set()
    again = "" if source.is_main else " with the same --local or --revision"
    for name in applications.APPLICATIONS:
        different, others = compared(target, name, source)
        found += [f"{key} in {SPACE}: not as in Git, and Argo CD may not see it. Set it back: scripts/cluster.sh argocd sync {name}{again}" for key in different]
        found += others
        known |= named(rendered(name, source)).keys()
    kinds = ",".join(plural for kind, plural in KINDS.items() if kind != "ConfigMap")  # Kubernetes itself adds one of those
    live = named(applications.objects(target.kubectl("-n", SPACE, "get", kinds, "-o", "json").stdout))
    found += [f"{key} in {SPACE}: unknown to Git" for key in sorted(live.keys() - known)]
    return found + pod_problems(target, {key for key in known | live.keys() if key.startswith(STARTS_PODS)}, SPACE)


def restore(target: Target, name: str, source: Source) -> None:
    """After a sync, so that nothing but additions can differ. `source` comes from this computer. The Application in the cluster is only
    compared with it: whoever has taken Argo CD over could write there what this command then runs."""
    revision = applications.live(target, name).get("status", {}).get("sync", {}).get("revision")
    if revision != source.commit:
        raise Refused(f"{name} does not run commit {source.commit[:12]}, so additions by hand were not removed. Is it a test source (--local REF, "
                      "--revision BRANCH), or was something merged meanwhile? Then repeat")  # fmt: skip
    different, _ = compared(target, name, source)
    for key, (live, wanted) in different.items():
        set_back(target, SPACE, key, live, wanted)
    for key in different:
        if key.startswith(STARTS_PODS):
            target.kubectl("-n", SPACE, "rollout", "status", key.lower(), "--timeout=300s", timeout=320)
