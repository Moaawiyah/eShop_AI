#!/usr/bin/env bash
# Static checks of the Argo CD manifests (SHOP-087). Called by scripts/check_charts.sh, so CI runs it in the same job;
# it can also run alone. It needs kubectl, the pinned Helm, Python and Docker, but no cluster.
#
#   scripts/check_argocd.sh [<out-dir>]     (reports; default: a temporary folder)
#
# 1. download the official manifest and check its checksum   2. validate everything against Kubernetes and against
# Argo CD's own definitions   3. the project's rules and their negative tests (tests/argocd). Step 2 also has to refuse
# a manifest that was broken on purpose.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck source=../deployment/kubernetes/versions.env
source "$ROOT/deployment/kubernetes/versions.env"
export PATH="$HOME/.local/bin:$PATH" PYTHONPATH="$ROOT/scripts"
out="${1:-$(mktemp -d)}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
export ARGOCD_MANIFEST_CACHE="$out/download"

die() { echo "check_argocd.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }
conform() { # folder with manifests; the definitions themselves have no schema in either place
  docker run --rm -v "$1:/manifests:ro" -v "$out/schemas:/schemas:ro" "${KUBECONFORM_IMAGE:?}" -strict -summary \
    -kubernetes-version "${KUBERNETES_VERSION#v}" -skip CustomResourceDefinition \
    -schema-location "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/${KUBERNETES_SCHEMAS_COMMIT:?}/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json" \
    -schema-location '/schemas/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json' /manifests
}

say "Argo CD $ARGOCD_VERSION: manifest with the pinned checksum, built with this project's changes"
rm -rf "$out/manifests" "$out/schemas" "$out/broken"; mkdir -p "$out/manifests" "$out/schemas" "$out/broken"
python3 -m gitops.schemas "$out/manifests" "$out/schemas"

say "Validate against Kubernetes $KUBERNETES_VERSION and Argo CD $ARGOCD_VERSION"
conform "$out/manifests"
# A misspelled setting, which would silently switch the repair of manual changes off.
sed 's/selfHeal:/selfheal:/' "$out/manifests/eshop-app.yaml" >"$out/broken/eshop-app.yaml"
if report="$(conform "$out/broken" 2>&1)"; then die "kubeconform accepted a misspelled setting"; fi
[[ "$report" == *selfheal* ]] || die "kubeconform failed for another reason: $report"

say "Project rules and their negative tests"
python3 -m unittest discover -s "$ROOT/tests/argocd"
say "All Argo CD checks passed (reports: $out)"
