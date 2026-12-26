"""Local cluster files (SHOP-085): pins, isolation and the refusals of scripts/cluster.sh.

No cluster and no Docker needed: `docker`, `kind`, `helm` and `kubectl` are replaced by stubs that log
their calls. The behaviour inside a real cluster is proven by `scripts/cluster.sh proofs`.
"""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs import lifecycle, scan

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "cluster.sh"
K8S = REPO / "deployment" / "kubernetes"
PROOFS = K8S / "proofs"
STATE = REPO / ".cluster" / "eshop-unittest"  # a name no real cluster uses
OWN = f"{STATE}/kind-cluster.yaml:/etc/eshop-ai-cluster.yaml:ro"
OTHER = "/elsewhere/.cluster/eshop-unittest/kind-cluster.yaml:/etc/eshop-ai-cluster.yaml:ro"
PLATFORMS = ("darwin_arm64", "linux_amd64", "linux_arm64")
STUB = """#!/usr/bin/env bash
echo "{name} $*" >> "$STUB_LOG"
[ "{name}" != kubectl ] || echo "kubectl uses $KUBECONFIG $KUBECACHEDIR" >> "$STUB_LOG"
case "{name} $*" in
  "docker ps"*) printf '%s' "${{STUB_CLUSTER:-}}" ;;
  "docker info --format"*) echo "${{STUB_MEMORY:-8319705088}}" ;;
  "docker inspect --format {{{{range"*) echo "/lib/modules:/lib/modules:ro"; echo "${{STUB_MARK:-}}" ;;
  "docker inspect"*) echo true ;;
  "kind version"*) echo "kind ${{STUB_KIND:-v0.33.0}} go1.26.7 darwin/arm64" ;;
  "helm version"*) printf 'v4.3.3' ;;
  "kubectl version"*) echo '{{"clientVersion": {{"gitVersion": "'"${{STUB_KUBECTL:-v1.36.1}}"'"}}}}' ;;
esac
"""


def versions() -> dict[str, str]:
    lines = (K8S / "versions.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def documents() -> list[tuple[str, str]]:
    """Every object of the proof manifests as (file name, text)."""
    return [(path.name, text) for path in sorted(PROOFS.glob("*.yaml"))
            for text in re.split(r"^---$", path.read_text(encoding="utf-8"), flags=re.M)]  # fmt: skip


class PinTests(unittest.TestCase):
    def test_tools_have_a_checksum_per_platform_and_images_a_digest(self) -> None:
        pins = versions()
        for tool in ("KIND", "HELM"):
            self.assertRegex(pins[f"{tool}_VERSION"], r"^v\d+\.\d+\.\d+$")
            for platform in PLATFORMS:
                self.assertRegex(pins[f"{tool}_SHA256_{platform}"], r"^[0-9a-f]{64}$")
        for image in ("NODE_IMAGE", "POSTGRES_IMAGE", "REDIS_IMAGE", "MAILPIT_IMAGE", "KUBECONFORM_IMAGE"):
            self.assertRegex(pins[image], r"^[a-z./]+:[\w.-]+@sha256:[0-9a-f]{64}$")
        self.assertIn(f":{pins['KUBERNETES_VERSION']}@", pins["NODE_IMAGE"])
        self.assertRegex(pins["KUBERNETES_SCHEMAS_COMMIT"], r"^[0-9a-f]{40}$")

    def test_data_images_have_the_versions_of_compose(self) -> None:
        compose = (REPO / "compose.yaml").read_text(encoding="utf-8")
        manifests = (PROOFS / "data.yaml").read_text(encoding="utf-8")
        for key in ("POSTGRES_IMAGE", "REDIS_IMAGE"):
            image = versions()[key]
            self.assertIn(f"image: {image}\n", compose)  # tag and digest
            self.assertIn(f"image: eshop-local/{image.split('@')[0]}\n", manifests)
        self.assertIn(f"image: {versions()['MAILPIT_IMAGE']}\n", compose)


class ScanTests(unittest.TestCase):
    def verdict(self, critical: list[str], high: list[str]) -> tuple[bool, str]:
        with tempfile.TemporaryDirectory() as folder:
            for gate, ids in (("critical", critical), ("high", high)):
                found = [{"VulnerabilityID": item, "PkgName": "p"} for item in ids]
                (Path(folder) / f"gate-{gate}.json").write_text(json.dumps({"Results": [{"Vulnerabilities": found}]}))
            return scan.only_known(Path(folder), "CVE-1")

    def test_only_the_known_finding_is_accepted(self) -> None:
        self.assertTrue(self.verdict([], ["CVE-1"])[0])
        self.assertEqual(self.verdict(["CVE-2"], ["CVE-1"]), (False, "CVE-2"))
        self.assertFalse(self.verdict([], [])[0])  # the scanner failed for another reason

    def test_an_unfinished_scan_is_not_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(FileNotFoundError):
            scan.only_known(Path(folder), "CVE-1")


class InventoryTests(unittest.TestCase):
    def containers(self, *lines: str) -> list[str]:
        with mock.patch.object(lifecycle, "docker", return_value="\n".join(lines)):
            return lifecycle.inventory()["containers"]

    def test_only_a_crash_loop_may_change_its_state(self) -> None:
        before = self.containers("1 shop running", "2 looping restarting")
        self.assertEqual(before, self.containers("1 shop running", "2 looping running"))
        for state in ("exited", "paused"):
            self.assertNotEqual(before, self.containers(f"1 shop {state}", "2 looping running"))
        self.assertNotEqual(before, self.containers("1 shop running"))


class ManifestTests(unittest.TestCase):
    def test_cluster_is_reachable_from_this_computer_only(self) -> None:
        text = (K8S / "kind-cluster.yaml").read_text(encoding="utf-8")
        self.assertIn("apiServerAddress: 127.0.0.1", text)
        self.assertEqual(text.count("containerPort:"), 1)
        self.assertEqual(text.count("listenAddress: 127.0.0.1"), 1)
        self.assertEqual(text.count("role:"), 1)
        pod_range = re.search(r"podSubnet: (\S+)", text)
        assert pod_range
        self.assertIn(f"FORWARDED_ALLOW_IPS, value: {pod_range[1]}}}", (PROOFS / "app.yaml").read_text(encoding="utf-8"))

    def test_the_application_namespace_refuses_unsafe_pods(self) -> None:
        text = (K8S / "namespace.yaml").read_text(encoding="utf-8")
        minor = versions()["KUBERNETES_VERSION"].rsplit(".", 1)[0]
        self.assertIn("pod-security.kubernetes.io/enforce: restricted\n", text)
        self.assertIn(f"pod-security.kubernetes.io/enforce-version: {minor}\n", text)

    def test_every_pod_is_locked_down(self) -> None:
        pods = [(name, text) for name, text in documents() if "containers:" in text]
        self.assertEqual(len(pods), 11)
        for name, text in pods:
            for line in ("enableServiceLinks: false", "automountServiceAccountToken: false", "runAsNonRoot: true",
                         "seccompProfile: {type: RuntimeDefault}", "allowPrivilegeEscalation: false",
                         "readOnlyRootFilesystem: true", "capabilities: {drop: [ALL]}",
                         "imagePullPolicy: Never"):  # fmt: skip
                self.assertEqual(text.count(line), 1, f"{name}: {line}")
            self.assertRegex(text, r"limits: \{.*memory: \d+Mi\}", name)
            self.assertNotIn(":latest", text)
            self.assertNotRegex(text, r"hostNetwork|hostPath|hostPort|privileged: true")

    def test_a_stopping_pod_may_finish_its_work(self) -> None:
        # 5 s until the Service has moved, 20 s for open requests or the running job, 3 s for audit entries.
        for component in ("backend", "worker"):
            pod = next(text for _, text in documents() if f"name: {component}," in text and "containers:" in text)
            grace = re.search(r"terminationGracePeriodSeconds: (\d+)", pod)
            assert grace
            self.assertGreaterEqual(int(grace[1]), 40, component)

    def test_the_frontend_has_the_memory_limit_of_compose(self) -> None:
        compose = (REPO / "compose.yaml").read_text(encoding="utf-8")
        frontend = next(text for _, text in documents() if "name: frontend," in text and "containers:" in text)
        self.assertIn("limits: {memory: 768M}", compose)  # measured, docs/SECURITY.md section 9
        self.assertIn("limits: {memory: 768Mi}", frontend)

    def test_postgresql_cannot_run_the_root_helper_of_its_image(self) -> None:
        postgres = next(text for _, text in documents() if "kind: StatefulSet" in text)
        self.assertIn("mountPath: /usr/local/bin/gosu, subPath: gosu, readOnly: true", postgres)
        self.assertRegex(postgres, r"name: no-gosu, configMap: \{name: postgres-no-gosu, defaultMode: 0444\}")

    def test_secrets_are_never_in_a_manifest_and_the_frontend_gets_none(self) -> None:
        for name, text in documents():
            self.assertNotRegex(text, r"kind: Secret\b", name)
            self.assertNotRegex(text, r"(?i)(password|_key|salt)\w*(:|, value:)", name)
        frontend = [text for _, text in documents() if "name: frontend" in text and "containers:" in text]
        self.assertEqual(len(frontend), 1)
        self.assertNotRegex(frontend[0], r"secretRef|configMapRef|secretKeyRef")

    def test_only_the_migration_job_gets_the_migration_secret(self) -> None:
        users = [text for _, text in documents() if "migrate-secrets" in text and "containers:" in text]
        self.assertEqual(len(users), 1)
        self.assertIn("kind: Job", users[0])

    def test_policies_start_with_deny_and_only_the_frontend_is_open_to_the_host(self) -> None:
        policies = [text for name, text in documents() if name == "network-policies.yaml"]
        self.assertIn("podSelector: {}\n  policyTypes: [Ingress, Egress]\n", policies[0])
        self.assertNotRegex(policies[0], r"(?m)^  (ingress|egress):")
        open_to_host = [text for text in policies if "ipBlock" in text]
        self.assertEqual(len(open_to_host), 1)
        self.assertIn("metadata: {name: frontend,", open_to_host[0])
        self.assertIn("except: [10.244.0.0/16]", open_to_host[0])


class ScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.log = self.home / "calls.log"
        self.log.touch()
        for name in ("docker", "kind", "helm", "kubectl"):
            stub = self.home / name
            stub.write_text(STUB.format(name=name), encoding="utf-8")
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)

    def run_script(self, *args: str, **env: str) -> tuple[int, str]:
        # A name no real cluster uses, so that a file in .cluster/ can never belong to the developer.
        base = {"PATH": f"{self.home}:{os.environ['PATH']}", "HOME": str(self.home), "STUB_LOG": str(self.log),
                "ESHOP_CLUSTER_NAME": "eshop-unittest", "ESHOP_CLUSTER_PORT": "39999"}  # fmt: skip
        run = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, check=False,
                             stdin=subprocess.DEVNULL, env=base | env)  # fmt: skip
        self.addCleanup(subprocess.run, ["rm", "-rf", str(STATE)], check=False)
        return run.returncode, run.stdout + run.stderr

    def deletions(self) -> list[str]:
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [line for line in lines if re.search(r"delete| rm |create cluster", line)]

    def test_help_and_unknown_input(self) -> None:
        self.assertEqual(self.run_script("--help")[0], 0)
        for args in ((), ("nonsense",), ("up", "--force"), ("down", "everything")):
            self.assertNotEqual(self.run_script(*args)[0], 0, args)
        self.assertEqual(self.deletions(), [])

    def test_foreign_cluster_names_and_ports_are_refused(self) -> None:
        for name in ("kind", "production", "eshop;ls", "../eshop"):
            code, output = self.run_script("down", "--yes", ESHOP_CLUSTER_NAME=name)
            self.assertEqual((code, "refused" in output), (1, True), name)
        for port in ("80", "08080", "70000"):
            self.assertEqual(self.run_script("up", ESHOP_CLUSTER_PORT=port)[0], 1, port)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "")

    def test_wrong_tool_versions_stop_before_anything_is_created(self) -> None:
        for env in ({"STUB_KIND": "v0.32.0"}, {"STUB_KUBECTL": "v1.34.0"}, {"STUB_KUBECTL": "v1.38.0"}):
            self.assertEqual(self.run_script("up", **env)[0], 1, env)
        self.assertEqual(self.run_script("up", STUB_MEMORY="4294967296")[0], 1)
        self.assertEqual(self.deletions(), [])

    def test_a_cluster_of_someone_else_or_another_definition_is_left_alone(self) -> None:
        for mark, expected in (("", "not created by this script"), (OTHER, "another folder (/elsewhere)")):
            for command in (("up",), ("images",), ("status",), ("secrets",), ("proofs",), ("down", "--yes")):
                code, output = self.run_script(*command, STUB_CLUSTER="abc\n", STUB_MARK=mark)
                self.assertEqual((code, expected in output), (1, True), (command, output))
        self.assertEqual(self.deletions(), [])

    def test_kubectl_never_uses_the_home_folder(self) -> None:
        self.run_script("status", STUB_CLUSTER="abc\n", STUB_MARK=OWN)
        used = {line for line in self.log.read_text(encoding="utf-8").splitlines() if line.startswith("kubectl uses")}
        self.assertEqual(used, {f"kubectl uses {STATE}/kubeconfig {STATE}/kubectl-cache"})

    def test_up_refuses_a_half_created_cluster_and_another_definition(self) -> None:
        code, output = self.run_script("up", STUB_CLUSTER="abc\n", STUB_MARK=OWN)
        self.assertEqual((code, "was interrupted" in output), (1, True), output)
        STATE.mkdir(parents=True, exist_ok=True)
        (STATE / "ready").touch()
        (STATE / "kind-cluster.yaml").write_text("other", encoding="utf-8")
        code, output = self.run_script("up", STUB_CLUSTER="abc\n", STUB_MARK=OWN)
        self.assertEqual((code, "another definition" in output), (1, True), output)
        self.assertEqual(self.deletions(), [])

    def test_down_asks_first_and_deletes_only_its_own_cluster(self) -> None:
        self.assertEqual(self.run_script("down")[0], 0)  # nothing there
        code, output = self.run_script("down", STUB_CLUSTER="abc\n", STUB_MARK=OWN)
        self.assertEqual((code, "--yes" in output), (1, True))
        self.assertEqual(self.deletions(), [])
        # Also one whose creation was interrupted (no `ready` file), and with the path as Docker Desktop shows it.
        code, output = self.run_script("down", "--yes", STUB_CLUSTER="abc\n", STUB_MARK=f"/host_mnt{OWN}")
        self.assertEqual(code, 0, output)
        self.assertEqual(len([line for line in self.deletions() if "kind delete cluster --name eshop-unittest " in line]), 1)


if __name__ == "__main__":
    unittest.main()
