"""The manifests of Argo CD fulfil the rules and fit to the charts (SHOP-087). Needs kubectl, Helm and, once, the network."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import render as charts
from chart_checks import rules as chart_rules
from gitops import applications, render, rules, rules_access, rules_apps, source

INSTALL, PROJECTS, APPS = render.installation(), render.file("projects.yaml"), render.applications()
KEEP = "Prune=false,Delete=false"


def named(kind: str, name: str) -> render.Document:
    return next(d for d in INSTALL if (d["kind"], d["metadata"]["name"]) == (kind, name))


class Manifests(unittest.TestCase):
    def test_everything_fulfils_the_rules(self) -> None:
        self.assertEqual(rules.problems(INSTALL, PROJECTS, APPS), [])

    def test_allowed_kinds_are_the_same_everywhere(self) -> None:
        """Project, rights in Kubernetes, watched kinds and charts: a new kind needs all of them."""
        used = {d["kind"] for chart in ("eshop-data", "eshop-app") for d in charts.local(chart)}
        self.assertEqual(used, {kind for _, kind in rules_apps.KINDS})
        self.assertEqual(used, chart_rules.KINDS)
        inclusions = named("ConfigMap", "argocd-cm")["data"]["resource.inclusions"]
        watched = {kind.strip() for group in re.findall(r"kinds: \[(.+)\]", inclusions) for kind in group.split(",")}
        self.assertEqual(watched, used | {"Pod", "ReplicaSet"})
        irregular = {"NetworkPolicy": "networkpolicies"}
        self.assertEqual({irregular.get(kind, f"{kind.lower()}s") for kind in watched},
                         {resource for key, wanted in rules_access.ROLES.items() if key[0] == "eshop" and key[1] != "argocd-view"
                          for _, resource, _, _ in wanted})  # fmt: skip

    def test_data_is_never_removed(self) -> None:
        """Three locks: the setting of the Application, the annotation, and no right to delete."""
        objects = {(d["kind"], d["metadata"]["name"]): d for c in ("eshop-data", "eshop-app") for d in charts.local(c)}
        for key in (("StatefulSet", "postgres"), ("PersistentVolumeClaim", "media")):
            self.assertEqual(objects[key]["metadata"]["annotations"]["argocd.argoproj.io/sync-options"], KEEP)
        claims = [key for key in objects if key[0] == "PersistentVolumeClaim"]
        self.assertEqual(claims, [("PersistentVolumeClaim", "media")])  # a new volume needs the annotation too
        removable = {resource for (space, _), wanted in rules_access.ROLES.items() if space == "eshop"
                     for _, resource, verb, _ in wanted if verb == "delete"}  # fmt: skip
        self.assertEqual(removable, {"deployments", "jobs", "networkpolicies"})

    def test_what_argocd_may_not_delete_it_never_tries_to(self) -> None:
        """Otherwise the sync that removes it from Git would fail. `eshop-data` removes nothing at all."""
        options = {(d["kind"], d["metadata"]["name"]): d["metadata"].get("annotations", {}).get("argocd.argoproj.io/sync-options", "")
                   for d in charts.local("eshop-app")}  # fmt: skip
        for (kind, name), value in options.items():
            if kind not in ("Deployment", "Job", "NetworkPolicy") or name.endswith("-default-deny"):
                self.assertIn("Prune=false", value, f"{kind} {name}")

    def test_the_tag_in_git_makes_a_valid_deployment(self) -> None:
        chart = charts.HELM / "eshop-app"
        tag = source.read_tag((charts.REPO / source.TAG_FILE).read_text(encoding="utf-8"))
        files = [part for name in rules_apps.VALUES["eshop-app"] for part in ("--values", str(chart / name))]
        run = charts.template("eshop-app", *files)
        self.assertEqual(run.returncode, 0, run.stderr)
        images = set(re.findall(r'image: "(\S+)"', run.stdout))
        self.assertEqual(images, {f"eshop-local/backend:{tag}", f"eshop-local/frontend:{tag}"})

    def test_constants_match_the_files(self) -> None:
        self.assertEqual((source.REPOSITORY, source.BRANCH), (rules_apps.REPOSITORY, "main"))
        self.assertEqual(set(applications.APPLICATIONS), set(rules_apps.PRUNE))
        pin = charts.pins()
        self.assertIn(f":{pin['ARGOCD_VERSION']}@sha256:", pin["ARGOCD_IMAGE"])
        self.assertRegex(pin["ARGOCD_COMMIT"], r"^[0-9a-f]{40}$")
        self.assertRegex(pin["ARGOCD_MANIFEST_SHA256"], r"^[0-9a-f]{64}$")

    def test_memory_stays_in_the_plan(self) -> None:
        total = {"requests": 0, "limits": 0}
        for name in rules.WORKLOADS:
            kind = "StatefulSet" if name.endswith("controller") else "Deployment"
            for container in named(kind, name)["spec"]["template"]["spec"]["containers"]:
                for side in total:
                    total[side] += int(container["resources"][side]["memory"].removesuffix("Mi"))
        self.assertLessEqual(total["requests"], 304)
        self.assertLessEqual(total["limits"], 1024)  # with the web page; 832 without it

    def test_the_test_source_is_as_strict_as_the_rest(self) -> None:
        documents = render.file("local-source.yaml")
        pod = next(d for d in documents if d["kind"] == "Pod")
        as_workload = {"metadata": pod["metadata"], "spec": {"replicas": None, "template": {"spec": pod["spec"]}}}
        self.assertEqual(rules.pod_problems(as_workload), [])
        self.assertIs(pod["spec"]["automountServiceAccountToken"], False)
        self.assertNotIn("receive-pack", str(pod))  # git daemon refuses pushes unless told otherwise
        policy = next(d for d in documents if d["metadata"]["name"] == "git-source-in")["spec"]
        self.assertEqual([rules.peer(p) for p in policy["ingress"][0]["from"]], [{"argocd-repo-server"}])
        service = next(d for d in documents if d["kind"] == "Service")
        self.assertNotIn("type", service["spec"])
        self.assertEqual({d["kind"] for d in documents}, {"Pod", "Service", "NetworkPolicy"})


if __name__ == "__main__":
    unittest.main()
