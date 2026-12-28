#!/usr/bin/env bash
# Static checks of the Helm charts (SHOP-086), of Argo CD (SHOP-087) and of the monitoring (SHOP-089). Same script in CI
# and locally; it needs the pinned Helm, kubectl, Python and Docker, but no cluster. Nothing is installed: kubeconform
# and Trivy run as containers pinned by digest.
#
#   scripts/check_charts.sh [<out-dir>]       (everything; reports; default: a temporary folder)
#   scripts/check_charts.sh --only charts|argocd|monitoring [<out-dir>]   (one part; CI runs each in a job of its own)
#   scripts/check_charts.sh --update-pictures (after an intended change: tests/charts/pictures as rendered now)
#
# The part `charts`: 1. helm lint   2. render   3. validation against the pinned Kubernetes version   4. the project's rules and
# their negative tests (tests/charts)   5. Trivy with the policy of trivy_scan.sh. Steps 3 and 5 also have to
# refuse a chart that was broken on purpose, so a scanner that sees nothing can't pass.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
CHARTS="$ROOT/deployment/helm"
# shellcheck source=../deployment/kubernetes/versions.env
source "$ROOT/deployment/kubernetes/versions.env"
export PATH="$HOME/.local/bin:$PATH"  # where `cluster.sh tools --install` puts Helm

die() { echo "check_charts.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }
found="$(helm version --template '{{.Version}}' 2>/dev/null)" || die "Helm is missing: scripts/cluster.sh tools --install"
[[ "$found" = "$HELM_VERSION" ]] || die "Helm $found found, $HELM_VERSION is pinned"

if [[ "${1:-}" = --update-pictures ]]; then PYTHONPATH="$ROOT/scripts" exec python3 -m chart_checks.picture; fi
only=all
if [[ "${1:-}" = --only ]]; then only="${2:-nothing}"; shift "$(( $# < 2 ? 1 : 2 ))"; fi
[[ "$only" =~ ^(all|charts|argocd|monitoring)$ ]] || die "--only knows charts, argocd and monitoring, not $only"
[[ "${1:-}" != -* ]] || die "unknown option $1"
out="${1:-$(mktemp -d)}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"

# Any commit will do here: the images are not needed.
LOCAL=(--values "$CHARTS/eshop-app/values-local.yaml" --set-string image.tag=0123456789ab)
render() { helm template "$1" "$CHARTS/$1" --namespace eshop --kube-version "$KUBERNETES_VERSION" "${@:2}"; }
conform() { # folder with manifests
  docker run --rm -v "$1:/manifests:ro" "${KUBECONFORM_IMAGE:?}" -strict -summary -kubernetes-version "${KUBERNETES_VERSION#v}" \
    -schema-location "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/${KUBERNETES_SCHEMAS_COMMIT:?}/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json" \
    /manifests
}

check_helm() {
  say "Lint and render (Helm $HELM_VERSION, Kubernetes $KUBERNETES_VERSION)"
  rm -rf "$out/rendered" "$out/broken"; mkdir -p "$out/rendered" "$out/broken"
  helm lint --strict --quiet "$CHARTS/eshop-data"
  helm lint --strict --quiet "${LOCAL[@]}" "$CHARTS/eshop-app"
  render eshop-data >"$out/rendered/eshop-data.yaml"
  render eshop-app "${LOCAL[@]}" >"$out/rendered/eshop-app.yaml"

  say "Validate against Kubernetes $KUBERNETES_VERSION"
  conform "$out/rendered"
  # A misspelled setting, which Kubernetes would drop with a warning: service links would be on again.
  sed 's/enableServiceLinks:/enableServiceLink:/' "$out/rendered/eshop-app.yaml" >"$out/broken/eshop-app.yaml"
  if report="$(conform "$out/broken" 2>&1)"; then die "kubeconform accepted a misspelled setting"; fi
  [[ "$report" == *enableServiceLink* ]] || die "kubeconform failed for another reason: $report"

  say "Project rules and their negative tests"
  python3 -m unittest discover -s "$ROOT/tests/charts"

  say "Trivy, rendered charts"
  "$ROOT/scripts/trivy_scan.sh" config "$out/trivy" "$out/rendered"
  [[ "$(jq '[.Results[]?.Target] | unique | length' "$out/trivy/trivy.json")" = 2 ]] || die "Trivy did not read both charts"
  sed 's/readOnlyRootFilesystem: true/readOnlyRootFilesystem: false/' "$out/rendered/eshop-app.yaml" >"$out/broken/eshop-app.yaml"
  if "$ROOT/scripts/trivy_scan.sh" config "$out/trivy-broken" "$out/broken" >/dev/null 2>&1; then die "Trivy accepted a writable root file system"; fi
  [[ "$(jq '[.Results[]?.Misconfigurations[]?] | length' "$out/trivy-broken/trivy.json")" -gt 0 ]] || die "Trivy failed for another reason"
  say "All chart checks passed (reports: $out)"
}

wanted() { [[ "$only" = all || "$only" = "$1" ]]; }
if wanted charts; then check_helm; fi
if wanted argocd; then "$ROOT/scripts/check_argocd.sh" "$out/argocd"; fi
if wanted monitoring; then "$ROOT/scripts/check_monitoring.sh" "$out/monitoring"; fi
