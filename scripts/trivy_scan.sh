#!/usr/bin/env bash
# Trivy scans with the SHOP-079 policy (docs/SECURITY.md section 15). Same script in CI and locally.
#
#   scripts/trivy_scan.sh image <image.tar> <out-dir>   (tar from `docker save`)
#   scripts/trivy_scan.sh config <out-dir> [<folder>]   (Dockerfiles and other IaC in the repo, or only in
#                                                        <folder>: the rendered Helm charts, SHOP-086)
#
# Image policy:   fail on any CRITICAL vulnerability or secret (fixed or not);
#                 fail on HIGH only when a fix exists (--ignore-unfixed).
#                 HIGH_GATE=report downgrades only the HIGH gate to a warning.
# Config policy:  fail on HIGH or CRITICAL misconfigurations.
# Exceptions:     active entries for scanner "trivy" in security/exceptions.toml (expiring).
# Outputs:        <out-dir>/trivy.json, trivy.sarif, summary.md; no secrets, no env files.
set -euo pipefail

# Trivy 0.77.0, pinned by digest. Bump deliberately (check the release notes), never use a tag.
TRIVY_IMAGE="${TRIVY_IMAGE:-aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36}"
HIGH_GATE="${HIGH_GATE:-enforce}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

mode="${1:?usage: trivy_scan.sh image <image.tar> <out-dir> | config <out-dir> [<folder>]}"
case "$mode" in
  image) tar_path="$(cd "$(dirname "${2:?image tar}")" && pwd)/$(basename "$2")"; out="${3:?out dir}" ;;
  config) out="${2:?out dir}"; src="$(cd "${3:-$repo}" && pwd)" ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
mkdir -p "$out/cache"
out="$(cd "$out" && pwd)"
ignore=(trivy-ignore)
[ "$mode" = image ] || ignore+=(--config)  # exceptions for misconfigurations exist in the config scan only
python3 "$repo/scripts/security_gate.py" "${ignore[@]}" > "$out/.trivyignore.yaml"

trivy() {
  docker run --rm -e TRIVY_CACHE_DIR=/w/cache -e TRIVY_NO_PROGRESS=true -e TRIVY_DISABLE_TELEMETRY=true \
    -v "$out:/w" "${EXTRA_MOUNTS[@]}" "$TRIVY_IMAGE" "$@"
}

# Compact list (id, package, versions) of a gate report; secrets are listed by rule and file only.
list_findings() {
  jq -r '.Results[]? | .Target as $t
    | (.Vulnerabilities[]? | "\(.Severity) \(.VulnerabilityID) \(.PkgName) \(.InstalledVersion) fix=\(.FixedVersion // "none")"),
      (.Secrets[]? | "\(.Severity) secret rule=\(.RuleID) file=\($t)")' "$1" | sort -u | head -n 60
}

status=0
if [ "$mode" = image ]; then
  EXTRA_MOUNTS=(-v "$tar_path:/image.tar:ro")
  # Full report (all severities; never fails). vuln only: secret findings are gated below.
  trivy image --quiet --input /image.tar --scanners vuln --ignorefile /w/.trivyignore.yaml \
    --format json -o /w/trivy.json
  trivy convert --format sarif -o /w/trivy.sarif /w/trivy.json
  # SBOM (CycloneDX) of the image contents, written before the gates so it exists when they fail.
  trivy image --quiet --input /image.tar --format cyclonedx -o /w/sbom.cdx.json
  { echo "### Trivy image scan"
    echo '| Severity | Findings | With a fix |'
    echo '|---|---|---|'
    for sev in CRITICAL HIGH MEDIUM LOW UNKNOWN; do
      jq -r --arg s "$sev" '[.Results[]?.Vulnerabilities[]? | select(.Severity==$s)] |
        "| \($s) | \(length) | \(map(select(.FixedVersion != null and .FixedVersion != "")) | length) |"' "$out/trivy.json"
    done; } | tee "$out/summary.md"
  echo "::group::Gate: CRITICAL vulnerabilities and secrets (any)"
  trivy image --quiet --input /image.tar --scanners vuln,secret --severity CRITICAL \
    --ignorefile /w/.trivyignore.yaml --format json -o /w/gate-critical.json --exit-code 1 || status=1
  list_findings "$out/gate-critical.json"
  echo "::endgroup::"
  echo "::group::Gate: HIGH vulnerabilities and secrets with a fix available"
  high=0
  trivy image --quiet --input /image.tar --scanners vuln,secret --severity HIGH --ignore-unfixed \
    --ignorefile /w/.trivyignore.yaml --format json -o /w/gate-high.json --exit-code 1 || high=1
  list_findings "$out/gate-high.json"
  echo "::endgroup::"
  if [ "$high" = 1 ]; then
    if [ "$HIGH_GATE" = enforce ]; then status=1
    else echo "::warning::HIGH findings with a fix exist; HIGH_GATE=$HIGH_GATE does not fail the job."; fi
  fi
else
  EXTRA_MOUNTS=(-v "$src:/src:ro")
  echo "::group::Gate: HIGH and CRITICAL misconfigurations"
  trivy config --quiet --severity HIGH,CRITICAL --ignorefile /w/.trivyignore.yaml --exit-code 1 \
    --skip-dirs '**/node_modules' --format json -o /w/trivy.json /src || status=1
  trivy convert --format sarif -o /w/trivy.sarif /w/trivy.json
  echo "::endgroup::"
  jq -r '"### Trivy config scan\n\(([.Results[]? | .MisconfSummary.Failures // 0] | add) // 0) HIGH or CRITICAL misconfiguration(s) in \([.Results[]?]|length) scanned file(s)."' \
    "$out/trivy.json" | tee "$out/summary.md"
fi
exit "$status"
