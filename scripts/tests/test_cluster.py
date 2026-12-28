"""Local cluster files (SHOP-085): pins, isolation and the refusals of scripts/cluster.sh.

No cluster and no Docker needed: `docker`, `kind`, `helm` and `kubectl` are replaced by stubs that log
their calls. The behaviour inside a real cluster is proven by `scripts/cluster.sh proofs`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cluster_proofs import lifecycle, pods, scan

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
  "docker version"*) echo arm64 ;;
  "docker exec"*crictl*) echo '"architecture": "arm64"' ;;
  "kind version"*) echo "kind ${{STUB_KIND:-v0.33.0}} go1.26.7 darwin/arm64" ;;
  "helm version"*) printf 'v4.3.3' ;;
  "kubectl version"*) echo '{{"clientVersion": {{"gitVersion": "'"${{STUB_KUBECTL:-v1.36.1}}"'"}}}}' ;;
esac
"""


def versions() -> dict[str, str]:
    lines = (K8S / "versions.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


class PinTests(unittest.TestCase):
    def test_tools_have_a_checksum_per_platform_and_images_a_digest(self) -> None:
        pins = versions()
        for tool in ("KIND", "HELM"):
            self.assertRegex(pins[f"{tool}_VERSION"], r"^v\d+\.\d+\.\d+$")
            for platform in PLATFORMS:
                self.assertRegex(pins[f"{tool}_SHA256_{platform}"], r"^[0-9a-f]{64}$")
        for image in ("NODE_IMAGE", "POSTGRES_IMAGE", "REDIS_IMAGE", "MAILPIT_IMAGE", "KUBECONFORM_IMAGE", "PROMETHEUS_IMAGE",
                      "ALERTMANAGER_IMAGE", "KUBE_STATE_METRICS_IMAGE", "GRAFANA_IMAGE", "OTEL_COLLECTOR_IMAGE", "JAEGER_IMAGE"):  # fmt: skip
            self.assertRegex(pins[image], r"^[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}$")
        self.assertIn(f":{pins['KUBERNETES_VERSION']}@", pins["NODE_IMAGE"])
        self.assertRegex(pins["KUBERNETES_SCHEMAS_COMMIT"], r"^[0-9a-f]{40}$")

    def test_data_images_have_the_versions_of_compose(self) -> None:
        compose = (REPO / "compose.yaml").read_text(encoding="utf-8")
        for key in ("POSTGRES_IMAGE", "REDIS_IMAGE", "MAILPIT_IMAGE"):
            image = versions()[key]
            self.assertIn(f"image: {image}\n", compose)  # tag and digest


class ScanTests(unittest.TestCase):
    def test_an_unfinished_scan_is_not_a_pass(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for gate in scan.GATES:
                with self.assertRaises(FileNotFoundError):
                    scan.main([folder])
                (Path(folder) / f"gate-{gate}.json").write_text("{}")
            self.assertEqual(scan.main([folder]), 0)
            (Path(folder) / "gate-high.json").write_text("")  # broken off while writing
            with self.assertRaises(json.JSONDecodeError):
                scan.main([folder])


class InventoryTests(unittest.TestCase):
    def changes(self, before: list[str], after: list[str]) -> list[str]:
        empty: dict[str, list[str]] = {kind: [] for kind in lifecycle.LISTS}
        return lifecycle.changes(empty | {"containers": before}, empty | {"containers": after})

    def test_only_a_known_crash_loop_may_change_its_state(self) -> None:
        before = ["1 shop running", "2 looping restarting"]
        self.assertEqual(self.changes(before, before), [])
        self.assertEqual(self.changes(before, ["1 shop running", "2 looping running"]), [])
        for after in (["1 shop restarting", "2 looping running"], ["1 shop exited", "2 looping running"],
                      ["1 shop running", "2 looping exited"], ["1 shop running"], [*before, "3 new running"]):  # fmt: skip
            self.assertNotEqual(self.changes(before, after), [], after)
        other = {kind: [] for kind in lifecycle.LISTS} | {"volumes": ["data"]}
        self.assertEqual(lifecycle.changes({kind: [] for kind in lifecycle.LISTS}, other), ["data"])


class ManifestTests(unittest.TestCase):
    def test_cluster_is_reachable_from_this_computer_only(self) -> None:
        text = (K8S / "kind-cluster.yaml").read_text(encoding="utf-8")
        self.assertIn("apiServerAddress: 127.0.0.1", text)
        self.assertEqual(text.count("containerPort:"), 1)
        self.assertEqual(text.count("listenAddress: 127.0.0.1"), 1)
        self.assertEqual(text.count("role:"), 1)
        # Nothing else that could open a port: the only addresses are this computer and the two ranges inside the cluster.
        settings = "\n".join(line.partition(" #")[0] for line in text.splitlines() if not line.lstrip().startswith("#"))
        self.assertEqual(set(re.findall(r"\d+\.\d+\.\d+\.\d+", settings)), {"127.0.0.1", "10.244.0.0", "10.96.0.0"})
        self.assertNotRegex(settings, r"::|hostNetwork|kubeadmConfigPatches|networking\.k8s")

    def test_the_rules_of_the_api_server_come_before_the_namespace_and_the_secrets(self) -> None:
        body = SCRIPT.read_text(encoding="utf-8").split("\nsecrets() {")[1].split("\n}")[0]
        self.assertLess(body.index("gitops admission"), body.index("cluster_secrets.py"))
        self.assertNotIn("namespace.yaml", body)  # admission.apply creates it after the rules

    def test_the_application_namespace_refuses_unsafe_pods(self) -> None:
        text = (K8S / "namespace.yaml").read_text(encoding="utf-8")
        minor = versions()["KUBERNETES_VERSION"].rsplit(".", 1)[0]
        self.assertIn("pod-security.kubernetes.io/enforce: restricted\n", text)
        self.assertIn(f"pod-security.kubernetes.io/enforce-version: {minor}\n", text)

    def test_the_proofs_use_the_charts_in_equally_strict_namespaces(self) -> None:
        self.assertEqual([path.name for path in PROOFS.iterdir()], ["namespaces.yaml"])  # no copies of the charts
        text = (PROOFS / "namespaces.yaml").read_text(encoding="utf-8")
        for line in re.findall(r"pod-security\S+ \S+", (K8S / "namespace.yaml").read_text(encoding="utf-8")):
            self.assertEqual(text.count(line), 2, line)

    def test_helper_pods_are_locked_down(self) -> None:
        for pod in pods.helpers("abc"):
            spec = pod["spec"]
            self.assertEqual((spec["enableServiceLinks"], spec["automountServiceAccountToken"]), (False, False))
            self.assertEqual(spec["securityContext"], {"runAsUser": 10001, "runAsNonRoot": True,
                                                       "seccompProfile": {"type": "RuntimeDefault"}})  # fmt: skip
            for container in spec["containers"]:
                self.assertEqual((container["securityContext"], container["imagePullPolicy"]), (pods.LOCKED, "Never"))
                self.assertIn("memory", container["resources"]["limits"])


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

    def test_a_download_with_another_checksum_is_not_installed(self) -> None:
        """`curl` writes a file that is not the pinned one, first for kind and then for Helm."""
        good = versions()
        for bad in ("kind", "helm"):
            (self.home / "curl").write_text('#!/usr/bin/env bash\nwhile [ $# -gt 1 ]; do [ "$1" != -o ] || out="$2"; shift; done\n'
                                            'echo "$1" > "$out"\n', encoding="utf-8")  # fmt: skip
            sha = f"#!/usr/bin/env bash\ncase \"$*\" in *{bad}*) echo {'0' * 64} ;; *) echo \"$GOOD\" ;; esac\n"
            for name, text in (("sha256sum", sha), ("tar", "#!/usr/bin/env bash\n"), ("install", '#!/usr/bin/env bash\necho "install $*" >> "$STUB_LOG"\n')):  # fmt: skip
                (self.home / name).write_text(text, encoding="utf-8")
            for name in ("curl", "sha256sum", "tar", "install"):
                (self.home / name).chmod(0o755)
            platform = f"{os.uname().sysname.lower()}_{os.uname().machine.replace('x86_64', 'amd64').replace('aarch64', 'arm64')}"
            code, output = self.run_script("tools", "--install", GOOD=good[f"KIND_SHA256_{platform}"])
            self.assertEqual((code, "checksum mismatch" in output), (1, True), output)
            self.assertNotIn("install ", self.log.read_text(encoding="utf-8"))

    def test_wrong_tool_versions_stop_before_anything_is_created(self) -> None:
        for env in ({"STUB_KIND": "v0.32.0"}, {"STUB_KUBECTL": "v1.34.0"}, {"STUB_KUBECTL": "v1.38.0"}):
            self.assertEqual(self.run_script("up", **env)[0], 1, env)
        self.assertEqual(self.run_script("up", STUB_MEMORY="4294967296")[0], 1)
        self.assertEqual(self.deletions(), [])

    def test_a_cluster_of_someone_else_or_another_definition_is_left_alone(self) -> None:
        for mark, expected in (("", "not created by this script"), (OTHER, "another folder (/elsewhere)")):
            for command in (("up",), ("images",), ("images", "0123abc"), ("status",), ("secrets",), ("proofs",), ("down", "--yes"),
                            ("argocd", "status"), ("argocd", "uninstall", "--yes"),
                            ("monitoring", "up"), ("monitoring", "down", "--yes"), ("monitoring", "tracing", "on")):  # fmt: skip
                code, output = self.run_script(*command, STUB_CLUSTER="abc\n", STUB_MARK=mark)
                self.assertEqual((code, expected in output), (1, True), (command, output))
        self.assertEqual(self.deletions(), [])

    def test_deploy_and_images_check_their_input_before_they_start(self) -> None:
        for args in (("deploy", "--nonsense"), ("deploy", "--revision", "-x"), ("deploy", "--local", "no-such-commit")):
            self.assertNotEqual(self.run_script(*args)[0], 0, args)
        self.assertEqual(self.log.read_text(encoding="utf-8"), "")
        for commit, expected in (("HEAD", "is not a commit"), ("--help", "is not a commit"), ("0123456789abcdef", "unknown here")):
            code, output = self.run_script("images", commit, STUB_CLUSTER="abc\n", STUB_MARK=OWN)
            self.assertEqual((code, expected in output), (1, True), output)
        self.assertNotIn("buildx", self.log.read_text(encoding="utf-8"))

    def load_images(self, own_scan: int, gates: str) -> tuple[int, str]:
        """`images` in a copy of the script, with a scanner that ends as told and leaves these gate files."""
        copy = self.home.resolve() / "copy"
        for folder in ("scripts/cluster_proofs", "deployment/kubernetes"):
            shutil.copytree(REPO / folder, copy / folder, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        shutil.copy(SCRIPT, copy / "scripts")
        (copy / "scripts" / "trivy_scan.sh").write_text(
            f'#!/usr/bin/env bash\ncase "$3" in *backend|*frontend) exit {own_scan} ;; esac\n'
            f'for gate in {gates}; do echo "{{}}" > "$3/gate-$gate.json"; done\nexit 1\n', encoding="utf-8")  # fmt: skip
        (copy / "scripts" / "trivy_scan.sh").chmod(0o755)
        (self.home / "git").write_text('#!/usr/bin/env bash\ncase "$*" in *rev-parse*) echo 0123456789ab ;; esac\n', encoding="utf-8")
        (self.home / "git").chmod(0o755)
        self.log.write_text("", encoding="utf-8")
        run = subprocess.run(["bash", str(copy / "scripts" / "cluster.sh"), "images"], capture_output=True, text=True, check=False,
                             env={"PATH": f"{self.home}:{os.environ['PATH']}", "HOME": str(self.home), "STUB_LOG": str(self.log),
                                  "STUB_CLUSTER": "abc\n", "STUB_MARK": f"{copy}/.cluster/eshop/kind-cluster.yaml:/etc/eshop-ai-cluster.yaml:ro"})  # fmt: skip
        return run.returncode, run.stdout + run.stderr

    def test_an_image_with_a_finding_or_without_a_finished_scan_is_not_loaded(self) -> None:
        for own_scan, gates, expected in ((1, "critical high", "the scan of eshop-local/backend"),
                                          (0, "critical", "the scan of postgres:"), (0, "", "the scan of postgres:")):  # fmt: skip
            code, output = self.load_images(own_scan, gates)
            self.assertEqual((code, expected in output), (1, True), output)
            loaded = self.log.read_text(encoding="utf-8").count("kind load")
            self.assertEqual(loaded, 0 if own_scan else 2, output)
        self.assertEqual(self.load_images(0, "critical high")[0], 0)
        code = SCRIPT.read_text(encoding="utf-8")  # every image goes through the lock of `argocd unblock`
        self.assertEqual(re.findall(r"^(.*)kind load", code, re.M), ['  PYTHONPATH="$ROOT/scripts" python3 -m cluster_proofs.lock "$STATE" '])

    def test_the_access_data_never_disappear_for_another_command(self) -> None:
        """`kind` fails after half of the file: the old one has to stay as it was, and nothing else may be left."""
        STATE.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, STATE, True)
        (STATE / "kubeconfig").write_text("old", encoding="utf-8")
        (self.home / "kind").write_text("#!/usr/bin/env bash\necho half\nexit 1\n", encoding="utf-8")
        (self.home / "kind").chmod(0o755)
        code, output = self.run_script("status", STUB_CLUSTER="abc\n", STUB_MARK=OWN)
        self.assertEqual((code, "does not give the access data" in output), (1, True), output)
        self.assertEqual([(path.name, path.read_text(encoding="utf-8")) for path in STATE.glob("kubeconfig*")], [("kubeconfig", "old")])
        self.assertIn("mv -f", SCRIPT.read_text(encoding="utf-8").split("write_kubeconfig() {")[1].split("\n}")[0])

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
