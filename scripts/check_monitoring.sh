#!/usr/bin/env bash
# Static checks of the monitoring stack (SHOP-089). Called by scripts/check_charts.sh, so CI runs it in the same job; it
# can also run alone. It needs kubectl, the pinned Helm, Python and Docker, but no cluster.
#
#   scripts/check_monitoring.sh [<out-dir>]     (reports; default: a temporary folder)
#
# 1. build the manifests   2. validation against the pinned Kubernetes version   3. the project's rules, the metric
# contract, promtool, amtool and a real Alertmanager with a real mail catcher, each with negative tests
# (tests/monitoring)   4. Trivy. Steps 2 and 4 also have to refuse manifests that were broken on purpose.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck source=../deployment/kubernetes/versions.env
source "$ROOT/deployment/kubernetes/versions.env"
export PATH="$HOME/.local/bin:$PATH"
out="${1:-$(mktemp -d)}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"

die() { echo "check_monitoring.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }
conform() { # folder with manifests
  docker run --rm -v "$1:/manifests:ro" "${KUBECONFORM_IMAGE:?}" -strict -summary -kubernetes-version "${KUBERNETES_VERSION#v}" \
    -schema-location "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/${KUBERNETES_SCHEMAS_COMMIT:?}/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json" \
    /manifests
}

say "Monitoring: build and validate against Kubernetes $KUBERNETES_VERSION"
rm -rf "$out/manifests" "$out/broken"; mkdir -p "$out/manifests" "$out/broken"
kubectl kustomize "$ROOT/monitoring" >"$out/manifests/monitoring.yaml"
kubectl kustomize "$ROOT/monitoring/tracing" >"$out/manifests/tracing.yaml"
conform "$out/manifests"
# A misspelled setting, which Kubernetes would drop with a warning: every pod would get a token again.
sed 's/automountServiceAccountToken:/automountServiceAccountTokens:/' "$out/manifests/monitoring.yaml" >"$out/broken/monitoring.yaml"
if report="$(conform "$out/broken" 2>&1)"; then die "kubeconform accepted a misspelled setting"; fi
[[ "$report" == *automountServiceAccountTokens* ]] || die "kubeconform failed for another reason: $report"

say "Project rules, alerts, dashboards and mail, with their negative tests"
python3 -m unittest discover -s "$ROOT/tests/monitoring"

say "Trivy, manifests of the monitoring"
"$ROOT/scripts/trivy_scan.sh" config "$out/trivy" "$out/manifests"
[[ "$(jq '[.Results[]?.Target] | unique | length' "$out/trivy/trivy.json")" = 2 ]] || die "Trivy did not read both files"
sed 's/readOnlyRootFilesystem: true/readOnlyRootFilesystem: false/' "$out/manifests/monitoring.yaml" >"$out/broken/monitoring.yaml"
if "$ROOT/scripts/trivy_scan.sh" config "$out/trivy-broken" "$out/broken" >/dev/null 2>&1; then die "Trivy accepted a writable root file system"; fi
[[ "$(jq '[.Results[]?.Misconfigurations[]?] | length' "$out/trivy-broken/trivy.json")" -gt 0 ]] || die "Trivy failed for another reason"
say "All monitoring checks passed (reports: $out)"
