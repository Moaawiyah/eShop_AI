"""The commands of `scripts/cluster.sh argocd` (SHOP-087) against a cluster that exists only in memory.

The manifests themselves are tested in tests/argocd; the behaviour in a real cluster needs the live run.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gitops import applications, images, install, source, verify, web

TAG, OLD = "a" * 12, "b" * 12
MAIN = source.Source(source.REPOSITORY, "main", "c" * 40)
LOCAL = source.Source(source.LOCAL_REPOSITORY, "local", "d" * 40)


def healthy(name: str, at: source.Source = MAIN) -> dict[str, Any]:
    application = applications.wanted(name, at)
    application["status"] = {
        "sync": {"status": "Synced", "revision": at.commit,
                 "comparedTo": {"source": copy.deepcopy(application["spec"]["source"])}},
        "health": {"status": "Healthy"},
        "operationState": {"phase": "Succeeded", "syncResult": {"revision": at.commit}},
    }  # fmt: skip
    return application


def pod(component: str, tag: str = TAG, digest: str = "sha256:1") -> dict[str, Any]:
    image = f"eshop-local/{verify.WORKLOADS[component]}:{tag}"
    return {"metadata": {"name": f"{component}-1"}, "spec": {"containers": [{"image": image}]},
            "status": {"containerStatuses": [{"imageID": f"docker.io/x@{digest}", "ready": True}]}}  # fmt: skip


class FakeTarget:
    """Answers like the cluster and remembers what was asked of it."""

    cluster, state = "eshop-unittest", Path("/nonexistent")

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.live = {name: healthy(name) for name in applications.APPLICATIONS}
        self.pods = {name: [pod(name)] for name in verify.WORKLOADS}
        self.loaded = {f"eshop-local/{c}:{TAG}": "sha256:1" for c in images.COMPONENTS}
        self.answers: dict[str, str] = {}
        self.api = ["172.19.0.2"]

    def kubectl(self, *args: str, stdin: str | None = None, check: bool = True, timeout: float = 0) -> Any:
        self.calls.append(" ".join(args) + (f" <<{json.loads(stdin)['metadata']['name']}" if stdin and stdin[0] == "{" else ""))
        out = next((text for key, text in self.answers.items() if key in self.calls[-1]), "")
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    def get(self, kind: str, *args: str, namespace: str = "") -> dict[str, Any]:
        if kind == "application":
            self.calls.append(f"read {args[0]}")
            return copy.deepcopy(self.live[args[0]])
        if kind == "secret":
            return {"data": {"password": base64.b64encode(b"hunter2-secret").decode()}}
        if kind == "endpointslices":
            return {"items": [{"endpoints": [{"addresses": [address]}]} for address in self.api]}
        return {"items": copy.deepcopy(self.pods[args[1].split("=")[1]])}

    def create(self, manifest: dict[str, Any], *, check: bool = True) -> None:
        self.calls.append(f"create {manifest['metadata']['name']}")

    def node_exec(self, *args: str) -> str:
        if args[-1] not in self.loaded:
            raise subprocess.CalledProcessError(1, args)
        return json.dumps({"status": {"id": "sha256:config", "repoDigests": [f"docker.io/x@{self.loaded[args[-1]]}"]}})


class Base(unittest.TestCase):
    def setUp(self) -> None:
        self.target: Any = FakeTarget()
        self.output = io.StringIO()
        silence = contextlib.redirect_stdout(self.output)
        silence.__enter__()
        self.addCleanup(silence.__exit__, None, None, None)

    def refused(self, text: str) -> Any:
        return self.assertRaisesRegex(source.Refused, text)


class SourceTests(Base):
    def test_only_one_quoted_tag_is_accepted(self) -> None:
        self.assertEqual(source.read_tag(f'image:\n  tag: "{TAG}"\n'), TAG)
        for text in ("", "image:\n  tag: latest\n", f"image:\n  tag: {TAG}\n", f'  tag: "{TAG}"\n  tag: "{OLD}"\n'):
            with self.subTest(text=text), self.refused("no single image tag"):
                source.read_tag(text)

    def test_a_name_can_never_become_an_option_of_git(self) -> None:
        for name in ("--upload-pack=x", "-x", "a b", "a;b", "a:b", "+main"):
            with self.subTest(name=name), self.refused("is not a branch"):
                source.resolve(name)

    def test_a_test_source_changes_nothing_but_the_source(self) -> None:
        for name in applications.APPLICATIONS:
            before, after = applications.committed(name), applications.wanted(name, LOCAL)
            self.assertEqual((after["spec"]["source"].pop("repoURL"), after["spec"]["source"].pop("targetRevision")),
                             (source.LOCAL_REPOSITORY, "local"))  # fmt: skip
            del before["spec"]["source"]["repoURL"], before["spec"]["source"]["targetRevision"]
            self.assertEqual(before, after)


class PromotionTests(Base):
    def promote(self, *, merged: bool = True, build: int = 0, **options: bool) -> str:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "values.yaml"
            file.write_text(f'# why\nimage:\n  tag: "{OLD}"\n', encoding="utf-8")
            full = TAG + "a" * 28
            answers = {"rev-parse": full, "merge-base": full if merged else "e" * 40}
            effect = subprocess.CalledProcessError(build, "x") if build else None
            with mock.patch.object(images, "git", lambda *a: answers.get(a[0], "")), \
                    mock.patch.object(images.subprocess, "run", side_effect=effect) as run:  # fmt: skip
                try:
                    images.promote(self.target, TAG, allow_unmerged=options.get("allow_unmerged", False), file=file)
                finally:
                    self.builds, self.text = [call.args[0][1:] for call in run.call_args_list], file.read_text(encoding="utf-8")
            return self.text

    def test_the_tag_is_written_after_the_images_are_in_the_cluster(self) -> None:
        self.assertEqual(self.promote(), f'# why\nimage:\n  tag: "{TAG}"\n')
        self.assertEqual(self.builds, [["images", TAG]])

    def test_nothing_is_written_when_something_fails(self) -> None:
        with self.refused("nobody reviewed it"):
            self.promote(merged=False)
        self.assertEqual((self.builds, OLD in self.text), ([], True))
        with self.assertRaises(subprocess.CalledProcessError):  # the build or the scan
            self.promote(build=1)
        self.assertIn(OLD, self.text)
        self.target.loaded.popitem()
        with self.refused("not in the cluster: eshop-local/frontend"):
            self.promote()
        self.assertIn(OLD, self.text)

    def test_an_unmerged_commit_needs_the_option(self) -> None:
        self.assertIn(TAG, self.promote(merged=False, allow_unmerged=True))


class DeploymentTests(Base):
    def test_the_database_is_healthy_before_the_application_is_created(self) -> None:
        applications.deploy(self.target, MAIN)
        steps = [c for c in self.target.calls if "<<" in c or c.startswith("read")]
        projects = ["apply -f - <<eshop", "apply -f - <<default"]
        self.assertEqual((sorted(steps[:2]), steps[2]), (sorted(projects), "apply -f - <<eshop-data"))
        self.assertLess(steps.index("read eshop-data"), steps.index("apply -f - <<eshop-app"))
        self.target.calls.clear()
        self.target.live["eshop-data"]["status"]["health"]["status"] = "Progressing"
        with mock.patch.dict(applications.APPLICATIONS, {"eshop-data": 0}), self.refused("eshop-data is not healthy"):
            applications.deploy(self.target, MAIN)
        self.assertNotIn("apply -f - <<eshop-app", self.target.calls)

    def specs(self) -> dict[str, Any]:
        """Name -> the last content that replaced the whole specification."""
        found = {}
        for call in (c for c in self.target.calls if "--type=json" in c):
            [replace, finalizers] = json.loads(call[call.index("[") :])
            self.assertEqual((replace["op"], replace["path"], finalizers["value"]), ("replace", "/spec", []))
            found[call.split()[4]] = replace["value"]
        return found

    def test_the_project_allows_a_test_source_only_when_asked(self) -> None:
        for at in (MAIN, LOCAL):
            self.target.calls.clear()
            applications.apply_projects(self.target, at)
            specs = self.specs()
            self.assertEqual((specs.keys(), specs["eshop"]["sourceRepos"]), ({"eshop", "default"}, [at.url]))
            self.assertFalse(specs["default"].get("sourceRepos"))

    def test_what_somebody_added_to_an_application_is_removed(self) -> None:
        """`kubectl apply` keeps it: a parameter for Helm would survive `argocd install`."""
        applications.deploy(self.target, MAIN)
        for name in applications.APPLICATIONS:
            self.assertEqual(self.specs()[name], applications.committed(name)["spec"])

    def test_an_old_result_is_not_taken_for_the_new_one(self) -> None:
        application = healthy("eshop-app")
        application["spec"]["source"]["targetRevision"] = "other"
        self.assertEqual(applications.state(application)[0], "Unknown")
        application = healthy("eshop-app")
        application["status"]["operationState"] = {"phase": "Failed", "syncResult": {"revision": "older"}}
        self.assertEqual(applications.state(application)[2], "none")
        application["status"]["operationState"]["syncResult"]["revision"] = MAIN.commit
        self.assertEqual(applications.state(application)[2], "Failed")

    def test_a_commit_that_needs_no_sync_is_deployed(self) -> None:
        """Seen live: after the revert of a failed migration the cluster already matches, and Argo CD starts nothing."""
        status = self.target.live["eshop-app"]["status"]
        for operation in ({"phase": "Failed", "syncResult": {"revision": "older"}}, {}):
            status["operationState"] = operation
            applications.wait_for(self.target, "eshop-app", 0)
        status["sync"]["status"] = "OutOfSync"
        with self.refused("is not healthy after 0 s"):
            applications.wait_for(self.target, "eshop-app", 0)

    def left(self, name: str, *resources: tuple[str, str, bool]) -> None:
        """As Argo CD reports objects that are not in Git any more."""
        status = self.target.live[name]["status"]
        status["sync"]["status"] = "OutOfSync"
        status["resources"] = [{"kind": "Deployment", "name": "backend", "status": "Synced"}] + [
            {"kind": kind, "namespace": "eshop", "name": name, "status": "OutOfSync"} | ({"requiresPruning": True} if extra else {}) for kind, name, extra in resources]  # fmt: skip

    def test_objects_that_stay_are_named_at_once_and_the_application_is_deployed_all_the_same(self) -> None:
        """Seen live: `install` waited 7 minutes for eshop-data and never went on to eshop-app."""
        self.left("eshop-data", ("NetworkPolicy", "watchdog-to-redis-in", True))
        self.left("eshop-app", ("Service", "worker-metrics", True), ("Service", "backend-metrics", True))
        with mock.patch.object(applications.time, "sleep", side_effect=AssertionError("it waited")), self.assertRaises(source.Refused) as error:
            applications.deploy(self.target, MAIN)
        self.assertIn("apply -f - <<eshop-app", self.target.calls)
        for text in (f"commit {MAIN.commit[:12]} runs", "delete networkpolicy watchdog-to-redis-in", "delete service backend-metrics worker-metrics", "argocd verify"):
            self.assertIn(text, str(error.exception))

    def test_only_safe_names_get_into_a_command(self) -> None:
        """The text comes from the cluster, and somebody will copy it."""
        good = {"kind": "Service", "namespace": "eshop", "name": "worker-metrics"}
        bad = [{"kind": "service; curl evil x", "namespace": "eshop", "name": "x"}, {"kind": "Service", "namespace": "eshop", "name": "x; rm -rf ~"},
               {"kind": "Service", "namespace": "eshop", "name": "--all"}, {"kind": "Service", "namespace": "eshop", "name": "x\n  rm -rf ~"},
               {"kind": "Service", "namespace": "kube-system", "name": "kube-dns"}, {"kind": "PersistentVolumeClaim", "namespace": "eshop", "name": "data-postgres-0"},
               {"kind": "Service", "namespace": "eshop"}, {"kind": "Service", "namespace": "eshop", "name": "a\x1b[2J\u202e"}]  # fmt: skip
        lines = str(applications.Stays("c" * 40, [good, *bad])).splitlines()
        self.assertEqual([line.strip() for line in lines if "kubectl" in line], ["kubectl -n eshop delete service worker-metrics"])
        self.assertEqual(len([line for line in lines if "no command for this one" in line]), len(bad))
        self.assertEqual(len(lines), len(bad) + 3)  # nothing began a line of its own
        self.assertTrue("".join(lines).isascii() and "\x1b" not in "".join(lines))
        with self.refused("not a whole commit hash"):
            applications.Stays("c; rm -rf ~", [good])

    def test_another_commit_than_the_asked_one_is_not_called_running(self) -> None:
        self.left("eshop-data", ("NetworkPolicy", "a", True))
        for name in applications.APPLICATIONS:
            with self.subTest(name):
                self.target.live[name]["status"]["sync"]["revision"] = "f" * 40
                with self.assertRaisesRegex(source.Refused, f"{name}: Argo CD compared commit 'ffffffffffff' and not cccccccccccc") as error:
                    applications.deploy(self.target, MAIN)
                self.assertNotIn("runs", str(error.exception))
                self.target.live[name]["status"]["sync"]["revision"] = MAIN.commit

    def test_a_sync_that_still_runs_is_waited_for(self) -> None:
        """Until its end nobody knows whether something stays."""
        self.left("eshop-data", ("NetworkPolicy", "a", True))
        self.target.live["eshop-data"]["status"]["operationState"]["phase"] = "Running"
        with self.refused("eshop-data is not healthy after 0 s"):
            applications.wait_for(self.target, "eshop-data", 0)

    def test_other_differences_are_still_waited_for(self) -> None:
        cases = [("eshop-data", ("NetworkPolicy", "a", True), ("Service", "redis", False)),  # a real change is on its way
                 ("eshop-app", ("Deployment", "watchdog", True)),  # Argo CD removes that itself
                 ("eshop-app",)]  # fmt: skip
        for name, *resources in cases:
            with self.subTest(name), self.refused(f"{name} is not healthy after 0 s"):
                self.setUp()
                self.left(name, *resources)
                applications.wait_for(self.target, name, 0)
        self.setUp()
        self.left("eshop-data", ("Service", "a", True))
        self.target.live["eshop-data"]["status"]["health"]["status"] = "Progressing"
        with self.refused("is not healthy after 0 s"):
            applications.wait_for(self.target, "eshop-data", 0)

    def test_a_failed_sync_ends_the_wait_at_once(self) -> None:
        self.target.live["eshop-app"]["status"]["operationState"] |= {"phase": "Failed", "message": "job migrate failed"}
        with self.refused("failed and is not repeated: job migrate failed"):
            applications.wait_for(self.target, "eshop-app", 5)

    def test_pods_that_do_not_start_end_the_wait_but_a_short_moment_does_not(self) -> None:
        self.target.live["eshop-app"]["status"]["health"]["status"] = "Degraded"
        clock = iter(range(0, 9000, 50))
        with mock.patch.object(applications.time, "monotonic", side_effect=lambda: next(clock)), mock.patch.object(applications.time, "sleep"):
            with self.assertRaisesRegex(source.Refused, "the new pods do not start"):
                applications.wait_for(self.target, "eshop-app", 8000)
            states = [("Synced", health, "Succeeded") for health in ("Degraded", "Progressing", "Degraded", "Healthy")]
            with mock.patch.object(applications, "state", side_effect=states):
                applications.wait_for(self.target, "eshop-app", 8000)

    def test_a_sync_by_hand_has_the_limits_of_the_automatic_one(self) -> None:
        applications.start_sync(self.target, "eshop-data")
        patch = next(c for c in self.target.calls if '"operation"' in c)
        operation = json.loads(patch[patch.index("{"):])["operation"]
        self.assertIs(operation["sync"]["prune"], False)
        self.assertEqual(operation["retry"]["limit"], 3)


class VerifyTests(Base):
    def problems(self, at: source.Source = MAIN) -> list[str]:
        with (
            mock.patch.object(verify, "tag_at", return_value=TAG),
            mock.patch.object(verify.admission, "problems", return_value=self.rules),
            mock.patch.object(verify.admission, "unapproved", return_value=self.unapproved),
            mock.patch.object(verify.own, "problems", return_value=self.own),
            mock.patch.object(verify.deployed, "problems", return_value=self.deployed),
            mock.patch.object(verify.deployed, "rendered", return_value=self.chart),
            mock.patch.object(verify.watchdog_account, "problems", return_value=self.account),
        ):
            return verify.problems(self.target, at)

    chart: tuple[dict[str, Any], ...] = ({"kind": "Deployment", "metadata": {"name": "watchdog"}},)

    account: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    unapproved: tuple[str, ...] = ()
    own: tuple[str, ...] = ()
    deployed: tuple[str, ...] = ()

    def test_the_rules_of_the_api_server_are_part_of_it(self) -> None:
        self.rules, self.unapproved, self.own = ("a rule is missing",), ("a Service is not approved",), ("a role was changed",)
        self.deployed = ("a container was added",)
        self.assertEqual(self.problems(), ["a rule is missing", "a Service is not approved", "a role was changed", "a container was added"])

    def test_a_commit_from_before_the_watchdog_needs_none(self) -> None:
        self.target.pods["watchdog"] = []
        self.assertEqual(self.problems(), ["watchdog: no pod"])
        self.chart = ()  # a rollback past the release that brought it
        self.account = ("nobody asks",)
        self.assertEqual(self.problems(), [])

    def test_the_account_of_the_watchdog_is_part_of_it(self) -> None:
        self.account = ("watchdog: its account is missing",)
        self.assertEqual(self.problems(), ["watchdog: its account is missing"])
        self.target.pods["watchdog"] = []  # nobody to ask
        self.assertEqual(self.problems(), ["watchdog: no pod"])

    def test_a_cluster_like_git(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_a_finalizer_that_would_delete_everything(self) -> None:
        self.target.live["eshop-app"]["metadata"]["finalizers"] = ["resources-finalizer.argocd.argoproj.io"]
        self.assertEqual(self.problems(), ["eshop-app: deleting it would delete the application too (finalizer)"])

    def test_a_reverted_failure_is_no_difference(self) -> None:
        self.target.live["eshop-app"]["status"]["operationState"] = {"phase": "Failed", "syncResult": {"revision": "older"}}
        self.assertEqual(self.problems(), [])

    def test_every_difference_is_found(self) -> None:
        live, pods = self.target.live, self.target.pods
        cases = [
            ("is not healthy", "Degraded", lambda: live["eshop-app"]["status"]["health"].update(status="Degraded")),
            ("not synced", "OutOfSync", lambda: live["eshop-data"]["status"]["sync"].update(status="OutOfSync")),
            ("older commit", "Git is at cccc", lambda: live["eshop-app"]["status"]["sync"].update(revision="f" * 40)),
            ("self-heal off", "definition was changed",
             lambda: live["eshop-app"]["spec"]["syncPolicy"]["automated"].update(selfHeal=False)),
            ("parameter override", "other values", lambda: live["eshop-app"]["spec"]["source"]["helm"].update(parameters=[1])),
            ("older image", f"Git says {TAG}", lambda: pods.update(worker=[pod("worker", OLD)])),
            ("same tag, other content", "not the one that is loaded",
             lambda: pods.update(backend=[pod("backend", TAG, "sha256:2")])),
            ("image never loaded", "worker-1: not ready (ErrImageNeverPull)", lambda: pods["worker"][0].update(status={
                "containerStatuses": [{"imageID": "", "ready": False, "state": {"waiting": {"reason": "ErrImageNeverPull"}}}]})),
            ("no pod", "frontend: no pod", lambda: pods.update(frontend=[])),
            ("second, older pod", "backend-1: runs", lambda: pods["backend"].append(pod("backend", OLD))),
        ]  # fmt: skip
        for name, expected, change in cases:
            with self.subTest(name):
                self.setUp()
                live, pods = self.target.live, self.target.pods
                change()
                found = self.problems()
                self.assertTrue([text for text in found if expected in text], found)

    def test_a_test_source_is_never_reported_as_main(self) -> None:
        self.target.live = {name: healthy(name, LOCAL) for name in applications.APPLICATIONS}
        self.assertTrue([text for text in self.problems() if "TEST SOURCE" in text])
        self.assertEqual(self.problems(LOCAL), [])


class InstallTests(Base):
    def test_a_changed_manifest_is_refused_and_removed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / f"argocd-{install.pins()['ARGOCD_VERSION']}.yaml"
            file.write_text("kind: Namespace\n", encoding="utf-8")
            with self.refused("checksum mismatch"):
                install.upstream(Path(folder))
            self.assertFalse(file.exists())

    def test_nothing_starts_without_images_and_secrets(self) -> None:
        with self.refused("cluster.sh images"):
            install.check_ready(self.target)
        pin = install.pins()
        self.target.loaded = {f"eshop-local/{pin[key].split('@')[0]}": "x" for key in ("ARGOCD_IMAGE", "REDIS_IMAGE")}
        self.target.answers = {"get secrets": "secret/postgres-secrets\n"}
        with self.refused("missing: redis-secrets, watchdog-secrets"):
            install.check_ready(self.target)
        self.target.answers = {"get secrets": "\n".join(f"secret/{name}" for name in install.HOLDERS)}
        install.check_ready(self.target)
        self.assertFalse([c for c in self.target.calls if not c.startswith("-n eshop get")])

    def test_the_redis_password_is_created_once(self) -> None:
        install.prepare(self.target)
        self.assertIn("create argocd-redis", self.target.calls)
        self.target.calls.clear()
        self.target.answers = {"get secret argocd-redis": "secret/argocd-redis"}
        install.prepare(self.target)
        self.assertNotIn("create argocd-redis", self.target.calls)

    def test_the_network_rule_gets_the_address_of_the_api_server(self) -> None:
        with mock.patch.object(install, "manifests", return_value=f"cidr: {install.API_SERVER}") as text:
            self.assertEqual(install.fitted(self.target), "cidr: 172.19.0.2/32")
            for addresses in ([], ["172.19.0.2", "172.19.0.3"]):
                self.target.api = addresses
                with self.refused("not clear: nothing installed"):
                    install.fitted(self.target)
            self.target.api, text.return_value = ["172.19.0.2"], "cidr: 0.0.0.0/0"
            with self.refused("not clear: nothing installed"):
                install.fitted(self.target)

    def test_uninstall_leaves_the_application(self) -> None:
        self.target.answers = {"get crd": "x", "get application": "x"}
        with mock.patch.object(install, "manifests", return_value="---"):
            install.uninstall(self.target)
            removed = [c for c in self.target.calls if "delete" in c]
            self.assertEqual(len([c for c in removed if "--cascade=orphan" in c]), 2)
            self.assertIn("delete --ignore-not-found", removed[-1])  # Argo CD itself goes last
            self.target.calls.clear()
            self.target.live["eshop-data"]["metadata"]["finalizers"] = ["resources-finalizer.argocd.argoproj.io"]
            with self.refused("would delete the application"):
                install.uninstall(self.target)
        self.assertFalse([c for c in self.target.calls if "delete" in c])


class WebTests(Base):
    def test_the_page_stops_with_the_command_and_the_password_is_never_shown(self) -> None:
        for tool in ("/usr/bin/pbcopy", None):
            self.target.calls.clear()
            effects = [None, KeyboardInterrupt] if tool else [KeyboardInterrupt]  # the clipboard, then the port-forward
            with mock.patch.object(web.shutil, "which", return_value=tool), \
                    mock.patch.object(web.subprocess, "run", side_effect=effects) as run:  # fmt: skip
                web.serve(self.target, 8080)
            self.assertIn("--address=127.0.0.1", run.call_args.args[0])
            self.assertIn("--replicas=1", self.target.calls[0])
            self.assertIn("--replicas=0", self.target.calls[-1])
        shown = self.output.getvalue()
        self.assertIn("clipboard", shown)
        self.assertNotIn("hunter2", shown)
        self.assertNotIn(base64.b64encode(b"hunter2-secret").decode(), shown)


if __name__ == "__main__":
    unittest.main()
