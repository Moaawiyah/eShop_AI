"""A real API server of the pinned Kubernetes version refuses what deployment/kubernetes/admission.yaml forbids (SHOP-087,
docs/SECURITY.md 16.1). It runs with etcd in two containers, without a node, so nothing here needs or touches a cluster.
Called by scripts/check_argocd.sh; needs Docker and kubectl."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from chart_checks import network, services
from cluster_proofs.core import Report, Target, pins, wait_until
from gitops import admission, admission_cases
from gitops.proofs import limits
from monitoring import metrics_access

NAME = f"eshop-admission-test-{os.getpid()}"
ARGOCD = "--as=system:serviceaccount:argocd:argocd-application-controller"
SLICES = "--as=system:serviceaccount:kube-system:endpointslice-controller"
KUBECONFIG = """apiVersion: v1
kind: Config
clusters: [{{name: kind-test, cluster: {{server: "https://{address}", insecure-skip-tls-verify: true}}}}]
users: [{{name: admin, user: {{token: "{token}"}}}}]
contexts: [{{name: kind-test, context: {{cluster: kind-test, user: admin}}}}]
current-context: kind-test
"""
# The rights that Argo CD has in the cluster, so that only the rules of the API server are asked here.
RIGHTS = {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": "test"},
          "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "cluster-admin"},
          "subjects": [{"kind": "Group", "name": f"system:serviceaccounts:{space}", "apiGroup": "rbac.authorization.k8s.io"}
                       for space in ("argocd", "kube-system")]}  # fmt: skip
target: Target


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.strip()


def stop() -> None:
    subprocess.run(["docker", "rm", "--force", "--volumes", f"{NAME}-api", f"{NAME}-etcd"], capture_output=True, check=False)
    subprocess.run(["docker", "network", "rm", NAME], capture_output=True, check=False)


def setUpModule() -> None:
    global target
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    state, token = Path(folder.name).resolve(), secrets.token_hex(24)
    subprocess.run(["openssl", "genrsa", "-out", str(state / "sa.key"), "2048"], capture_output=True, check=True)
    (state / "tokens.csv").write_text(f"{token},admin,admin,system:masters\n", encoding="utf-8")
    unittest.addModuleCleanup(stop)
    pin = pins()
    docker("network", "create", NAME)
    docker("run", "--detach", "--name", f"{NAME}-etcd", "--network", NAME, "--memory", "256m", pin["ETCD_IMAGE"], "etcd",
           "--listen-client-urls=http://0.0.0.0:2379", f"--advertise-client-urls=http://{NAME}-etcd:2379",
           "--data-dir=/tmp/etcd", "--unsafe-no-fsync")  # fmt: skip
    docker("run", "--detach", "--name", f"{NAME}-api", "--network", NAME, "--memory", "768m", "--publish", "127.0.0.1::6443",
           "--volume", f"{state}:/state:ro", pin["APISERVER_IMAGE"], "kube-apiserver", f"--etcd-servers=http://{NAME}-etcd:2379",
           "--service-account-issuer=https://kubernetes.default.svc", "--service-account-key-file=/state/sa.key",
           "--service-account-signing-key-file=/state/sa.key", "--token-auth-file=/state/tokens.csv",
           "--authorization-mode=RBAC", "--service-cluster-ip-range=10.96.0.0/16", "--cert-dir=/tmp/certs")  # fmt: skip
    config = state / "kubeconfig"
    config.touch(mode=0o600)
    config.write_text(KUBECONFIG.format(address=docker("port", f"{NAME}-api", "6443"), token=token), encoding="utf-8")
    target = Target("test", 1, state)
    if not wait_until(lambda: target.kubectl("get", "--raw", "/readyz", check=False).returncode == 0, 120):
        raise RuntimeError(docker("logs", "--tail", "20", f"{NAME}-api"))
    admission.apply(target)  # returns only when the rules are in force
    target.create(RIGHTS)


def send(manifest: admission.Object, *options: str) -> tuple[bool, str]:
    run = target.kubectl("apply", "--server-side", "--force-conflicts", "-f", "-", *options, stdin=json.dumps(manifest), check=False)
    return run.returncode == 0, run.stderr.strip()


def by_hand(address: str) -> tuple[admission.Object, admission.Object]:
    slice_ = {"apiVersion": "discovery.k8s.io/v1", "kind": "EndpointSlice", "addressType": "IPv4",
              "metadata": {"name": "postgres-x", "namespace": "eshop", "labels": {"kubernetes.io/service-name": "postgres"}},
              "endpoints": [{"addresses": [address]}], "ports": [{"port": 5432, "protocol": "TCP"}]}  # fmt: skip
    endpoints = {"apiVersion": "v1", "kind": "Endpoints", "metadata": {"name": "postgres", "namespace": "eshop"},
                 "subsets": [{"addresses": [{"ip": address}], "ports": [{"port": 5432}]}]}  # fmt: skip
    return slice_, endpoints


class Admission(unittest.TestCase):
    def refused(self, manifest: admission.Object, reason: str, *options: str) -> None:
        good, text = send(manifest, "--dry-run=server", *options)
        self.assertFalse(good, "ACCEPTED")
        self.assertIn(reason, text)
        self.assertIn(f"eshop admission {admission.revision(admission.text())}:", text)

    def test_1_every_forbidden_object_is_refused_when_it_is_new(self) -> None:
        for case in admission_cases.cases():
            with self.subTest(case.text):
                self.refused(case.manifest, case.reason)

    def test_2_the_approved_objects_are_accepted_and_nothing_can_change_them(self) -> None:
        approved = [admission.service(name) for name in services.expected()] + [admission.policy(name) for name in network.approved()]
        for manifest in approved:
            with self.subTest(manifest["metadata"]["name"]):
                self.assertEqual(send(manifest, ARGOCD), (True, ""))
        for case in (case for case in admission_cases.cases() if case.update):
            with self.subTest(case.text):  # sent as the live proofs do it
                good, text = limits.send(target, case.manifest, ARGOCD)
                self.assertEqual((good, case.reason in text), (False, True), text)
        for manifest in approved:
            self.assertEqual(limits.send(target, manifest, ARGOCD)[0], True, manifest["metadata"]["name"])
        self.assertEqual(admission.problems(target) + admission.unapproved(target), [])

    def test_2_the_three_metrics_services_with_exactly_the_rights_of_argo_cd(self) -> None:
        """The live proof itself, here with an account that has only the real Role (docs/SECURITY.md 16.1). Without the rules or with
        one more right it fails."""
        for name in services.expected():
            self.assertEqual(send(admission.service(name)), (True, ""))
        account = "--as=system:serviceaccount:limited:argocd-application-controller"
        role = (REPO / "deployment" / "argocd" / "install" / "access-services.yaml").read_text(encoding="utf-8")
        self.assertEqual(role.count("namespace: argocd}"), 1)
        role = role.replace("namespace: argocd}", "namespace: limited}")
        self.addCleanup(target.kubectl, "-n", "eshop", "delete", "role,rolebinding", "argocd-services")

        def failed() -> list[str]:
            report = Report()
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(metrics_access, "ARGOCD", account):
                metrics_access.prove_rights(target, report)
            self.assertGreater(len(report.checks), 80)
            return [f"{check.name}: {check.detail}" for check in report.failed]

        target.kubectl("apply", "-f", "-", stdin=role)
        self.assertTrue(wait_until(lambda: "yes" in target.kubectl("-n", "eshop", "auth", "can-i", "patch", "services", account, check=False).stdout, 20))
        self.assertEqual(failed(), [])
        target.kubectl("apply", "-f", "-", stdin=role.replace("create, patch]", "create, patch, delete]"))
        self.assertTrue(wait_until(lambda: "yes" in target.kubectl("-n", "eshop", "auth", "can-i", "delete", "services", account, check=False).stdout, 20))
        self.assertEqual(len(failed()), 4)  # the right itself, and each of the three Services

    def test_3_the_way_around_through_the_status(self) -> None:
        """Kubernetes itself refuses this, because no Service here can be a LoadBalancer."""
        patch = json.dumps({"status": {"loadBalancer": {"ingress": [{"ip": "203.0.113.7"}]}}})
        run = target.kubectl("-n", "eshop", "patch", "service", "backend", "--subresource=status", "--type=merge", "-p", patch, check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("status.loadBalancer.ingress: Forbidden", run.stderr)

    def test_3_only_kubernetes_writes_addresses(self) -> None:
        slice_, endpoints = by_hand("10.244.0.99")
        for manifest in (slice_, endpoints):
            for account in ((), (ARGOCD,)):
                self.refused(manifest, "only Kubernetes itself writes", *account)
        self.assertEqual(send(slice_, "--dry-run=server", SLICES)[0], True)

    def test_3_argo_cd_cannot_delete_the_default_deny(self) -> None:
        for name, account, allowed in (("eshop-app-default-deny", ARGOCD, False), ("eshop-data-default-deny", ARGOCD, False),
                                       ("worker-to-mailpit-in", ARGOCD, True), ("eshop-app-default-deny", "--as=admin", None)):  # fmt: skip
            options = () if allowed is None else (account,)
            run = target.kubectl("-n", "eshop", "delete", "networkpolicy", name, "--dry-run=server", *options, check=False)
            self.assertEqual(run.returncode == 0, allowed is not False, run.stderr)

    def test_3_other_namespaces_are_not_concerned(self) -> None:
        """The proofs of SHOP-086 install the charts elsewhere, with their own pods."""
        other = admission.service("backend") | {"metadata": {"name": "x", "namespace": "default"}}
        self.assertEqual(send(other, "--dry-run=server")[0], True)

    def test_4_a_weaker_or_missing_rule_is_noticed(self) -> None:
        def restored() -> None:
            target.kubectl("delete", admission.KINDS, "-l", admission.LABEL)
            admission.apply(target)

        self.addCleanup(restored)
        policy, binding = "validatingadmissionpolicy", "validatingadmissionpolicybinding"
        ignore = [{"op": "replace", "path": "/spec/failurePolicy", "value": "Ignore"}]
        never = [{"op": "add", "path": "/spec/matchConditions", "value": [{"name": "x", "expression": "false"}]}]
        warn = [{"op": "replace", "path": "/spec/validationActions", "value": ["Warn"]}]
        scope = [{"op": "replace", "path": "/spec/matchConstraints/resourceRules/0/scope", "value": "Cluster"}]
        exact = [{"op": "replace", "path": "/spec/matchConstraints/matchPolicy", "value": "Exact"}]
        some = [{"op": "replace", "path": "/spec/matchConstraints/objectSelector", "value": {"matchLabels": {"x": "y"}}}]
        elsewhere = [{"op": "add", "path": "/spec/matchResources", "value": {"namespaceSelector": {"matchLabels": {"x": "y"}}}}]
        for kind, name, change in ((policy, "eshop-services", ignore), (policy, "eshop-endpoints", never), (binding, "eshop-services", warn),
                                   (policy, "eshop-services", scope), (policy, "eshop-services", exact), (policy, "eshop-services", some),
                                   (binding, "eshop-services", elsewhere)):
            target.kubectl("patch", kind, name, "--type=json", "-p", json.dumps(change))
            self.assertEqual(len(admission.problems(target)), 1, (kind, name))
            target.kubectl("apply", "-f", "-", stdin=admission.text())
            restored()
        target.kubectl("delete", binding, "eshop-network-policies")
        self.assertIn("ValidatingAdmissionPolicyBinding eshop-network-policies", admission.problems(target)[0])

    def test_5_an_object_from_before_the_rules_is_found(self) -> None:
        target.kubectl("delete", admission.KINDS, "-l", admission.LABEL)
        self.addCleanup(target.kubectl, "-n", "eshop", "delete", "service", "early", "--ignore-not-found")
        early = admission.service("redis") | {"metadata": {"name": "early", "namespace": "eshop"}}
        self.assertTrue(wait_until(lambda: send(early)[0], 60))
        self.addCleanup(target.kubectl, "-n", "eshop", "delete", "endpointslice,endpoints", "--all")
        slice_, endpoints = by_hand("10.244.0.99")
        for manifest in (slice_, endpoints):
            self.assertEqual(send(manifest)[0], True)
        admission.apply(target)
        found = " ".join(admission.unapproved(target))
        self.assertIn("this Service name is not approved", found)
        self.assertIn("EndpointSlice postgres-x: leads to other addresses", found)
        self.assertIn("Endpoints postgres: leads to other addresses", found)


    def test_6_one_line_in_the_lists_approves_another_object(self) -> None:
        """As a later pull request does it: a Service named differently from its pods, and a caller in another namespace."""
        extra = services.Approved("eshop-app", "worker", 9999, "example", not_ready=True)
        caller = {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "elsewhere"}}, **network.pods("reader")}
        spec = {**network.pods("worker"), "policyTypes": ["Ingress"], "ingress": [{"from": [caller], "ports": network.tcp(9999)}]}
        self.refused(admission.policy("reader-to-worker-in", spec), "policy name is not approved")
        self.addCleanup(admission.apply, target)
        with mock.patch.dict(services.APPROVED, {"example": extra}):
            text = admission.text({"reader-to-worker-in": spec})
            admission.apply(target, text)
            service = admission.service("example")
        rule = spec["ingress"][0]
        wrong = [service | {"spec": service["spec"] | {"selector": service["spec"]["selector"] | {"app.kubernetes.io/component": "example"}}}]
        wrong += [admission.policy("reader-to-worker-in", spec | {"ingress": [rule | {"from": [peer]}]}) for peer in (
            network.pods("reader"), caller | {"namespaceSelector": {}}, {"namespaceSelector": caller["namespaceSelector"]},
            caller | {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "default"}}},
            caller | {"namespaceSelector": caller["namespaceSelector"] | {"matchExpressions": [{"key": "x", "operator": "Exists"}]}})]  # fmt: skip
        for manifest in (service, admission.policy("reader-to-worker-in", spec)):
            self.assertEqual(send(manifest, "--dry-run=server"), (True, ""))
        for manifest in wrong:
            good, error = send(manifest, "--dry-run=server")
            self.assertEqual((good, f"eshop admission {admission.revision(text)}:" in error), (False, True), error)


class Addresses(unittest.TestCase):
    """The addresses behind the Services, with a stub: a bare API server runs no pods."""

    def found(self, address: str = "10.244.0.5", port: int = 5432, component: str = "postgres", service: str = "postgres") -> list[str]:
        pod = {"kind": "Pod", "metadata": {"name": "p", "labels": {"app.kubernetes.io/component": component, "app.kubernetes.io/name": "eshop-data",
                                                                  "more": "x"}}, "status": {"podIP": "10.244.0.5"}}  # fmt: skip
        label = '"kubernetes.io/service-name": '
        text = json.dumps([pod, *by_hand(address)]).replace("5432", str(port)).replace(f'{label}"postgres"', f'{label}"{service}"')
        items = json.loads(text)
        stub = mock.Mock()
        stub.kubectl.return_value.stdout = json.dumps({"items": items})
        return admission.foreign_addresses(stub)

    def test_only_the_pods_of_the_service(self) -> None:
        self.assertEqual(self.found(), [])
        for change in ({"address": "10.244.0.6"}, {"port": 22}, {"component": "worker"}):
            self.assertEqual(len(self.found(**change)), 2, change)  # type: ignore[arg-type]
        for service in ("backend", "extra", ""):
            self.assertEqual(len(self.found(service=service)), 1, service)


class Text(unittest.TestCase):
    def test_traces_need_no_other_rules(self) -> None:
        """The two connections to the Collector are approved all the time, and the charts have them only while traces are on."""
        traces = {f"{name}-to-otel-collector-out" for name in network.TO_COLLECTOR}
        self.assertEqual(network.approved().keys() - network.expected().keys(), traces)
        self.assertEqual({name: admission.connection(network.approved()[name])["port"] for name in traces}, dict.fromkeys(traces, "4318"))

    def test_everything_approved_is_filled_in(self) -> None:
        text = admission.text()
        self.assertNotRegex(text, "@[A-Z]+@")
        for name in [*services.APPROVED, *network.approved()]:
            self.assertIn(f"'{name}'", text)

    def test_a_policy_that_the_rules_cannot_express_is_refused(self) -> None:
        good = network.approved()["worker-to-redis-in"]
        self.assertEqual(admission.connection(good)["port"], "6379")
        [rule] = good["ingress"]
        everybody = {"ipBlock": {"cidr": "0.0.0.0/0"}}
        for change in ({"ingress": [rule, rule]}, {"ingress": [rule | {"from": [*rule["from"], everybody]}]}, {"ingress": [{"ports": rule["ports"]}]},
                       {"ingress": [rule | {"ports": [{"port": 6379, "protocol": "UDP"}]}]}, {"policyTypes": ["Ingress", "Egress"]},
                       {"ingress": [rule | {"from": [rule["from"][0] | {"namespaceSelector": {}}]}]}, {"egress": [{}]}):  # fmt: skip
            with self.subTest(change), self.assertRaises((ValueError, KeyError)):
                admission.connection(good | change)

    def test_every_rule_is_needed_by_a_case(self) -> None:
        """Without its rule a case would be accepted or refused with another message, so no rule can disappear unnoticed."""
        reasons = [case.reason for case in admission_cases.cases()]
        for document in admission.documents(admission.text()):
            if document["metadata"]["name"] in ("eshop-services", "eshop-network-policies") and "validations" in document["spec"]:
                for rule in document["spec"]["validations"]:
                    with self.subTest(rule["message"]):
                        self.assertTrue([reason for reason in reasons if reason != "eshop admission" and reason in rule["message"]])

    def test_every_policy_is_strict_and_bound(self) -> None:
        documents = admission.documents(admission.text())
        policies = {d["metadata"]["name"]: d["spec"] for d in documents if d["kind"] == "ValidatingAdmissionPolicy"}
        bound = {d["metadata"]["name"]: d["spec"] for d in documents if d["kind"] == "ValidatingAdmissionPolicyBinding"}
        self.assertEqual(bound, {name: {"policyName": name, "validationActions": ["Deny"]} for name in policies})
        self.assertEqual(len(documents), 2 * len(policies))
        for name, spec in policies.items():
            self.assertEqual((name, spec["failurePolicy"], "matchConditions" in spec), (name, "Fail", False))
            self.assertEqual(spec["matchConstraints"]["namespaceSelector"], {"matchLabels": {"kubernetes.io/metadata.name": "eshop"}})
        self.assertEqual(len(set(re.findall(r"eshop admission (\S+):", admission.text()))), 1)

    def test_another_approved_object_changes_the_version(self) -> None:
        self.assertNotEqual(admission.revision(admission.text({limits.NAME: limits.SPEC})), admission.revision(admission.text()))


if __name__ == "__main__":
    unittest.main()
