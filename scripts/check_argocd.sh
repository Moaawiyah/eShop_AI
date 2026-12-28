#!/usr/bin/env bash
# Static checks of the Argo CD manifests (SHOP-087). Called by scripts/check_charts.sh, in CI in a job of its own; it
# can also run alone. It needs kubectl, the pinned Helm, Python and Docker, but no cluster.
#
#   scripts/check_argocd.sh [<out-dir>]     (reports; default: a temporary folder)
#
# 1. download the official manifest and check its checksum   2. validate everything against Kubernetes and against
# Argo CD's own definitions   3. the project's rules and their negative tests (tests/argocd)   4. the rules of the API server
# for Services and network policies, asked of a real one (tests/admission)   5. the two exceptions in Trivy. Step 2 also has
# to refuse a manifest that was broken on purpose.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# shellcheck source=../deployment/kubernetes/versions.env
source "$ROOT/deployment/kubernetes/versions.env"
# shellcheck source=kubeconform.sh
source "$ROOT/scripts/kubeconform.sh"
export PATH="$HOME/.local/bin:$PATH" PYTHONPATH="$ROOT/scripts"
out="${1:-$(mktemp -d)}"
mkdir -p "$out"
out="$(cd "$out" && pwd -P)"
export ARGOCD_MANIFEST_CACHE="$out/download"

die() { echo "check_argocd.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }

say "Argo CD $ARGOCD_VERSION: manifest with the pinned checksum, built with this project's changes"
rm -rf "$out/schema-cache" "$out/manifests" "$out/schemas" "$out/broken"; mkdir -p "$out/manifests" "$out/schemas" "$out/broken"
python3 -m gitops.schemas "$out/manifests" "$out/schemas"

say "Validate against Kubernetes $KUBERNETES_VERSION and Argo CD $ARGOCD_VERSION"
conform "$out/manifests" "$out/schema-cache" "$out/schemas"
# A misspelled setting, which would silently switch the repair of manual changes off.
sed 's/selfHeal:/selfheal:/' "$out/manifests/eshop-app.yaml" >"$out/broken/eshop-app.yaml"
if report="$(conform "$out/broken" "$out/schema-cache" "$out/schemas" 2>&1)"; then die "kubeconform accepted a misspelled setting"; fi
[[ "$report" == *selfheal* ]] || die "kubeconform failed for another reason: $report"

say "Project rules and their negative tests"
python3 -m unittest discover -s "$ROOT/tests/argocd"
say "Rules of the API server, asked of Kubernetes $KUBERNETES_VERSION (tests/admission)"
python3 -m unittest discover -s "$ROOT/tests/admission"
say "Trivy: each exception for KSV-0056 covers one rule in one file"
blocked() { # folder, rule: the scan has to fail, with exactly this rule
  if "$ROOT/scripts/trivy_scan.sh" config "$out/trivy" "$1" >/dev/null 2>&1; then die "Trivy accepted $1"; fi
  found="$(jq -r '[.Results[]?.Misconfigurations[]?.ID] | unique | join(" ")' "$out/trivy/trivy.json")"
  [[ "$found" = "$2" ]] || die "Trivy reports '$found' for $1 instead of $2"
}
case_with() { rm -rf "$out/scan/$1"; mkdir -p "$out/scan/$1/$(dirname "$2")"; cp "$ROOT/$access" "$out/scan/$1/$2"; }
for name in access access-services; do
  access="deployment/argocd/install/$name.yaml"
  case_with exact "$access"
  "$ROOT/scripts/trivy_scan.sh" config "$out/trivy" "$out/scan/exact" >/dev/null 2>&1 || die "Trivy refuses $access in spite of its exception"
  case_with other-file "deployment/argocd/install/$name-copy.yaml"
  blocked "$out/scan/other-file" KSV-0056
  case_with other-folder "deployment/other/install/$name.yaml"
  blocked "$out/scan/other-folder" KSV-0056
  case_with other-rule "$access"
  sed -E 's/resources: \[(deployments|services)\]/resources: ["*"]/' "$ROOT/$access" >"$out/scan/other-rule/$access"
  blocked "$out/scan/other-rule" KSV-0112
done
say "All Argo CD checks passed (reports: $out)"
