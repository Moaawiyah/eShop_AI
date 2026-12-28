"""What the checks see is what a cluster gets, and every difference is visible in the pull request (SHOP-086). Needs Helm."""

from __future__ import annotations

import copy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from chart_checks import check, inventory, network, picture, render, rules, sources

APP = render.local("eshop-app")
LOCAL = picture.USED["eshop-app"]
HIDDEN_JOB = """
apiVersion: batch/v1
kind: Job
metadata: {name: hidden}
spec: {template: {spec: {restartPolicy: Never, containers: [{name: x, image: example.test/x:1}]}}}
"""


class Copies(unittest.TestCase):
    """Works on a copy of the charts."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.charts = Path(folder.name)
        for chart in picture.USED:
            shutil.copytree(render.HELM / chart, self.charts / chart)
        self.app = self.charts / "eshop-app"

    def edit(self, path: str, old: str, new: str) -> None:
        file = self.charts / path
        text = file.read_text(encoding="utf-8")
        self.assertIn(old, text)
        file.write_text(text.replace(old, new, 1), encoding="utf-8")

    def changed(self, chart: str = "eshop-app") -> str:
        return "\n".join(picture.differences(self.charts / chart, picture.USED[chart]))


class Picture(Copies):
    def test_everything_passes_in_one_call(self) -> None:
        self.assertEqual(check.problems(), [])
        self.assertEqual(check.problems(folder=self.charts), [])

    def test_every_change_is_shown(self) -> None:
        cases = [
            ("eshop-app/templates/frontend.yaml", 'TRUSTED_PROXY_ADDRESSES, value: ""', 'TRUSTED_PROXY_ADDRESSES, value: "10.0.0.0/8"'),
            ("eshop-app/templates/_config.tpl", "LLM_PROVIDER: mock", "LLM_PROVIDER: mock\nRATE_LIMIT_X: \"0\""),
            ("eshop-app/templates/_pod.tpl", "runAsNonRoot: true", "supplementalGroups: [0]\n  runAsNonRoot: true"),
            ("eshop-app/templates/worker.yaml", "terminationGracePeriodSeconds: 40", "terminationGracePeriodSeconds: 41"),
            ("eshop-app/templates/media.yaml", "ReadWriteOnce", "ReadWriteMany"),
            ("eshop-app/values.yaml", "memory: 448Mi", "memory: 449Mi"),
            ("eshop-app/values-local.yaml", "assistant: true", "assistant: false"),
            ("eshop-data/files/redis/start-redis.sh", "set -", "echo x; set -"),
            ("eshop-data/values.yaml", "size: 2Gi", "size: 3Gi"),
        ]  # fmt: skip
        for path, old, new in cases:
            with self.subTest(path=path):
                self.setUp()
                self.edit(path, old, new)
                shown = self.changed(path.split("/")[0])
                self.assertIn("scripts/check_charts.sh --update-pictures", shown)
                self.assertRegex(shown, r"(?m)^\+[^+]")
                self.assertNotEqual(check.problems(folder=self.charts), [])

    def test_updating_the_picture_does_not_satisfy_the_rules(self) -> None:
        self.edit("eshop-app/templates/frontend.yaml", 'TRUSTED_PROXY_ADDRESSES, value: ""', 'TRUSTED_PROXY_ADDRESSES, value: "10.0.0.0/8"')
        pictures = self.charts / "pictures"
        picture.update(folder=self.charts, pictures=pictures)
        self.assertEqual(check.problems(folder=self.charts, pictures=pictures), ["frontend: TRUSTED_PROXY_ADDRESSES is not empty"])

    def test_only_the_commit_of_our_images_is_left_out(self) -> None:
        self.assertEqual((picture.PICTURES / "eshop-app.yaml").read_text(encoding="utf-8").count("@COMMIT@"), 5)
        for text in (f'  value: "{render.TAG}"\n', f'  image: "example.test/x:{render.TAG}"\n', '  image: "eshop-local/backend:latest"\n'):
            self.assertEqual(picture.without_commit(text), text)

    def test_traces_have_a_picture_and_exact_settings_of_their_own(self) -> None:
        """Off in the usual picture. On: two more connections and two more settings for each of two pods, and nothing else."""
        off, on = ((picture.PICTURES / f"{name}.yaml").read_text(encoding="utf-8") for name in ("eshop-app", "eshop-app-tracing"))
        self.assertNotIn("otel-collector", off)
        self.assertEqual((on.count("-to-otel-collector-out"), on.count("TRACING_OTLP_ENDPOINT")), (2, 2))
        documents = {tracing: render.parse(picture.rendered(self.app, *picture.arguments(self.app, LOCAL), *look))
                     for tracing, look in zip((False, True), picture.LOOKS["eshop-app"].values(), strict=True)}  # fmt: skip
        data = render.local("eshop-data")
        for state, app in documents.items():
            self.assertEqual(rules.problems(data, app, tracing=state) + network.differences(data + app, tracing=state), [])
            wrong = rules.problems(data, app, tracing=not state) + network.differences(data + app, tracing=not state)
            self.assertIn(f"backend: TRACING_ENABLED is not {str(not state).lower()}", wrong)
            self.assertEqual(len([text for text in wrong if "-to-otel-collector-out: " in text]), 2, wrong)

    def test_traces_go_to_the_collector_only(self) -> None:
        """Changed only for the time when they are on, so the usual picture stays the same."""
        self.edit("eshop-app/templates/_config.tpl", "http://otel-collector.monitoring", "http://collector.example")
        self.assertEqual(self.changed().count("committed/eshop-app-tracing.yaml"), 1)
        self.assertIn("backend: TRACING_OTLP_ENDPOINT is not http://otel-collector.monitoring.svc.cluster.local:4318", check.problems(folder=self.charts))

    def test_a_missing_picture_is_a_difference(self) -> None:
        self.assertNotEqual(picture.differences(self.app, LOCAL, pictures=self.charts), [])

    def test_a_values_file_that_names_the_commit(self) -> None:
        """As the Application of Argo CD does it. Without that file the scripts pass a commit of their own."""
        (self.app / "values-image.yaml").write_text('image:\n  tag: "abcdef012345"\n', encoding="utf-8")
        self.assertEqual(check.problems(folder=self.charts), [])
        self.assertIn("abcdef012345", picture.rendered(self.app, *picture.arguments(self.app, LOCAL)))
        self.assertEqual(sources.problems(self.app, LOCAL[:1]), ["eshop-app/values-image.yaml: not allowed in a chart"])
        (self.app / "values-image.yaml").unlink()
        self.assertEqual(check.problems({"eshop-data": (), "eshop-app": LOCAL[:1]}, folder=self.charts), [])

    def test_the_script_checks_what_is_used(self) -> None:
        for name, args in render.LOCAL.items():
            self.assertEqual(list(args), picture.arguments(render.HELM / name, picture.USED[name]))
        script = (render.REPO / "scripts" / "check_charts.sh").read_text(encoding="utf-8")
        self.assertIn("exec python3 -m chart_checks.picture", script)

    def test_an_unknown_option_is_refused(self) -> None:
        run = subprocess.run([str(render.REPO / "scripts" / "check_charts.sh"), "--update"], capture_output=True, text=True, check=False)
        self.assertEqual((run.returncode, "unknown option" in run.stderr), (1, True))


class SameInTheCluster(Copies):
    def hidden(self, text: str) -> None:
        """A template that shows nothing in one way of rendering must still be refused."""
        (self.app / "templates" / "zzz.yaml").write_text(text, encoding="utf-8")
        self.assertTrue([p for p in sources.problems(self.app, LOCAL) if "zzz.yaml" in p], text)

    def test_the_cases_of_the_review(self) -> None:
        for text in (
            '{{ $a := "{{/*" }}\n{{ if .Capabilities.APIVersions.Has "argoproj.io/v1alpha1" }}' + HIDDEN_JOB + '{{ end }}\n{{ $b := "*/}}" }}',
            '{{ if .Capabilities.APIVersions.Has "argoproj.io/v1alpha1" }}' + HIDDEN_JOB + "{{ end }}",
            '{{ $r := index . (printf "%s%s" "Rel" "ease") }}{{ if $r.IsUpgrade }}' + HIDDEN_JOB + "{{ end }}",
        ):
            self.hidden(text)
            self.assertEqual(render.template(self.app, *render.LOCAL["eshop-app"]).returncode, 0)  # Helm accepts all of them

    def test_the_ways_of_rendering_find_it_too(self) -> None:
        """Independent of the list of allowed actions."""
        for condition in ('.Capabilities.APIVersions.Has "argoproj.io/v1alpha1"', ".Release.IsUpgrade", f'ne .Values.image.tag "{render.TAG}"'):
            with self.subTest(condition=condition):
                (self.app / "templates" / "zzz.yaml").write_text("{{ if " + condition + " }}" + HIDDEN_JOB + "{{ end }}", encoding="utf-8")
                self.assertIn("+metadata: {name: hidden}", self.changed())
        (self.app / "templates" / "zzz.yaml").unlink()
        (self.app / "crds").mkdir()
        (self.app / "crds" / "x.yaml").write_text(HIDDEN_JOB, encoding="utf-8")
        self.assertIn("hidden", self.changed())

    def test_ways_to_render_something_else(self) -> None:
        cases = [
            '{{ lookup "v1" "Secret" "eshop" "backend-secrets" }}', "{{ tpl .Values.x . }}", "{{ if .Release.IsUpgrade }}",
            "{{ .Capabilities.KubeVersion }}", '{{ index . "Release" "Revision" }}', '{{ (index $ "Capabilities").APIVersions }}',
            "{{ if .Values.environment }}", '{{ else if eq .Values.image.tag "0123456789ab" }}', "{{ else }}", "{{ with .Values.x }}",
            "{{ now }}", '{{ getHostByName "x" }}', "{{ randAlpha 5 }}", '{{ ternary "a" "b" .Values.x }}', "{{ .Values.x | default 1 }}",
            '{{ env "HOME" }}', "{{ .Files.AsSecrets }}", "{{- /* x */ -}}{{ .Release.Namespace }}", "{{ $.Release.Revision }}",
            "{{\n  lookup\n}}", '{{ block "x" . }}', '{{ template "x" . }}', "{{ $x := . }}", "{{ $x := $ }}", "{{ toYaml . }}",
            '{{ printf "%v" . }}', "{{ range $k, $v := . }}", "{{ quote . }}", '{{ quote "root" . }}', "{{ $ctx.root.Release.IsInstall }}",
            "{{ .root.Capabilities }}", '{{ "a\\"b" }}', "{{ `raw` }}", "{{ 'a' }}", '{{ "{{" }}', '{{ "}}" }}', '{{ "/*" }}', '{{ "*/" }}',
            "{{ index $resources $side }}", '{{ index .Values (printf "%s" "x") }}', '{{ get . "Release" }}', "{{ set .Values $a $b }}",
            "{{ .Values.x", '{{ "open }}', "{{ /* no comment for Go */ }}", "{{/* a */ lookup */}}",
        ]  # fmt: skip
        for text in cases:
            with self.subTest(text=text):
                self.assertNotEqual(sources.template_problems(text), [])
        for text in ("{{- /* lookup {{ if }} */ -}}{{ .Values.x | quote }} lookup", "{{/*x*/}}", '{{ include "a" . | nindent 2 }}', "}} */"):
            self.assertEqual(sources.template_problems(text), [], text)

    def test_every_listed_action_is_used(self) -> None:
        texts = [path.read_text(encoding="utf-8") for path in render.HELM.glob("*/templates/*")]
        used = {" ".join(value for _, value in tokens) for text in texts for tokens in sources.actions(text)}
        self.assertEqual(sources.LISTED - used, set())

    def test_objects_that_only_an_installation_creates(self) -> None:
        for name in ("crds/x.yaml", "charts/x.tgz", "requirements.yaml", ".helmignore", "values-other.yaml"):
            with self.subTest(name=name):
                self.setUp()
                (self.app / name).parent.mkdir(exist_ok=True)
                (self.app / name).write_text("", encoding="utf-8")
                self.assertEqual(sources.problems(self.app, LOCAL), [f"eshop-app/{name.split('/')[0]}: not allowed in a chart"])

    def test_dependencies_in_every_spelling(self) -> None:
        about = (self.app / "Chart.yaml").read_text(encoding="utf-8")
        for line in ("dependencies: []", '"dependencies": []', "'dependencies': []", "? dependencies\n: []", '"depend\\x65ncies": []',
                     "dependencies   : []"):  # fmt: skip
            with self.subTest(line=line):
                (self.app / "Chart.yaml").write_text(about + line + "\n", encoding="utf-8")
                self.assertEqual(sources.problems(self.app, LOCAL), ["eshop-app/Chart.yaml: dependencies is not allowed"])

    def test_every_condition_both_ways_gives_only_approved_objects(self) -> None:
        """The other sides of the conditions in sources.LISTED, and the values for another environment."""
        app = render.LOCAL["eshop-app"]
        for args in ((*app, "--set", "features.notifications=false,features.assistant=false"),
                     (*app, "--set", "frontend.service.type=ClusterIP,frontend.service.nodePort=null"),
                     (*app, "--set", "media.storageClassName=other"), (*app, "--set", "tracing.enabled=true"), render.CLOUD):  # fmt: skip
            documents = render.parse(picture.rendered(render.HELM / "eshop-app", *args))
            self.assertEqual(inventory.differences("eshop-app", documents), [], args)
        other = render.parse(picture.rendered(render.HELM / "eshop-data", "--set", "postgres.storage.storageClassName=other"))
        self.assertEqual(rules.problems(other, copy.deepcopy(APP)), [])


if __name__ == "__main__":
    unittest.main()
