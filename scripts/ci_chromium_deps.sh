#!/usr/bin/env bash
# Installs Chromium for the end-to-end jobs without depending on an apt mirror (SHOP-080). Run from
# tests/e2e after `npm ci`.
#
# `playwright install-deps` downloads extra fonts that the English-only suite does not need; on a slow
# mirror that took over 12 minutes and used up the job limit. The runner image already ships the
# libraries Chromium links, so apt runs only when one of them is really missing, with a time limit.
set -euo pipefail

browsers="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}"
apt_limit="${CHROMIUM_DEPS_TIMEOUT_SECONDS:-300}"

npx playwright install chromium # downloads nothing when the browser cache already has this version

missing_libraries() {
  local found=0 binary libraries
  while IFS= read -r binary; do
    found=1
    # As Playwright's own host check does: libraries shipped next to the binary count as present.
    libraries="$(LD_LIBRARY_PATH="$(dirname "$binary")" ldd "$binary")" ||
      { echo "ci_chromium_deps: ldd failed on $binary" >&2; return 1; }
    awk '/not found/ { print $1 }' <<<"$libraries"
  done < <(find "$browsers" -type f \( -name chrome -o -name chrome-headless-shell -o -name headless_shell \))
  [ "$found" -eq 1 ] || { echo "ci_chromium_deps: no Chromium binary under $browsers" >&2; return 1; }
}

missing="$(missing_libraries)"
if [ -z "$missing" ]; then
  echo "ci_chromium_deps: all shared libraries of Chromium are present; apt is not needed"
  exit 0
fi

echo "ci_chromium_deps: missing libraries, installing with apt:" $missing
timeout "$apt_limit" npx playwright install-deps chromium
missing="$(missing_libraries)"
[ -z "$missing" ] || { echo "ci_chromium_deps: still missing: $missing" >&2; exit 1; }
