#!/usr/bin/env bash
# CI wrapper of the log leakage scan (SHOP-082; AC-036). Installs the pinned Gitleaks release (same
# version and checksum as .github/workflows/security.yml) unless one is on PATH, then runs
# scripts/log_leak_scan.py over a log directory with the secrets collected during the run.
#
#   scripts/ci_log_leak_scan.sh <log-dir> <secrets-file> <report.json> <source>...
#
# Each <source> is a file under <log-dir> that must exist and hold text (scanner --expect).
# `--secrets-file <file>` among them adds a further file; every secrets file must hold values.
#
# Exit status is the scanner's: 0 clean, 1 findings, 2 input error or missing evidence. Findings
# print file, line and a masked match only; the report holds no secret values. A missing secrets
# file, source list or source is an error (the capture did not run), never a silent pass.
set -euo pipefail

GITLEAKS_VERSION="8.30.1"
GITLEAKS_SHA256="551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

logs="${1:?usage: ci_log_leak_scan.sh <log-dir> <secrets-file> <report.json> <source>...}"
secrets="${2:?secrets file}"
report="${3:?report path}"
shift 3
[ "$#" -gt 0 ] || { echo "ci_log_leak_scan: name the expected log sources" >&2; exit 2; }
expect=()
extra=()
while [ "$#" -gt 0 ]; do
  if [ "$1" = --secrets-file ]; then
    extra+=(--secrets-file "${2:?--secrets-file needs a path}")
    shift 2
  else
    expect+=(--expect "$1")
    shift
  fi
done
[ "${#expect[@]}" -gt 0 ] || { echo "ci_log_leak_scan: name the expected log sources" >&2; exit 2; }

[ -d "$logs" ] || { echo "ci_log_leak_scan: no log directory (the log capture did not run)" >&2; exit 2; }
[ -s "$secrets" ] || { echo "ci_log_leak_scan: no secrets file or it is empty (the capture did not run)" >&2; exit 2; }

gitleaks="$(command -v gitleaks || true)"
if [ -z "$gitleaks" ]; then
  tmp="${RUNNER_TEMP:-$(mktemp -d)}/gitleaks-${GITLEAKS_VERSION}"
  mkdir -p "$tmp"
  archive="gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz"
  curl -sSfL --retry 3 -o "$tmp/$archive" \
    "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/${archive}"
  echo "${GITLEAKS_SHA256}  $tmp/$archive" | sha256sum --check --strict
  tar -xzf "$tmp/$archive" -C "$tmp" gitleaks
  gitleaks="$tmp/gitleaks"
fi

python3 "$repo/scripts/log_leak_scan.py" \
  --secrets-file "$secrets" --report "$report" "${expect[@]}" ${extra[@]+"${extra[@]}"} \
  --gitleaks "$gitleaks" --gitleaks-config "$repo/.gitleaks.toml" "$logs"
