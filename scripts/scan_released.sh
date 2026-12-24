#!/usr/bin/env bash
# Rescans the published release images (rel-05, AC-054). Called weekly by released-images.yml.
#
#   OWNER=<repository owner> scripts/scan_released.sh <out-dir> <version>...
#
# Every linux image of each version is pulled by digest and scanned by trivy_scan.sh with the same
# exceptions as CI. A published image cannot be rebuilt, so only CRITICAL fails (HIGH is reported).
# An image that cannot be read fails; the remaining images are still scanned.
set -euo pipefail

out="${1:?usage: scan_released.sh <out-dir> <version>...}"
shift
[ $# -gt 0 ] || { echo "::error::No released version to scan."; exit 1; }
owner="$(printf '%s' "${OWNER:?}" | tr "[:upper:]" "[:lower:]")"
scan="${TRIVY_SCAN:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/trivy_scan.sh}"
mkdir -p "$out"

status=0 seen=" "
for version in "$@"; do
  for image in backend frontend; do
    repo="ghcr.io/$owner/eshop-ai-$image"
    entries="$(docker buildx imagetools inspect "$repo:$version" --raw |
      jq -r '.manifests[]? | select(.platform.os == "linux") | "\(.platform.architecture) \(.digest)"')" || entries=""
    if [ -z "$entries" ]; then
      echo "::error::Cannot read the images of $repo:$version."
      status=1
      continue
    fi
    while read -r arch digest; do
      case "$seen" in *" $image@$digest "*) continue ;; esac
      seen="$seen$image@$digest "
      echo "== $repo:$version ($arch) $digest"
      # One work directory, so the Trivy database (work/cache) is downloaded once; reports are kept per image.
      dir="$out/work" keep="$out/$image-$version-$arch"
      mkdir -p "$dir" "$keep"
      rm -f "$dir/summary.md" "$dir/trivy.json"
      if docker pull --quiet --platform "linux/$arch" "$repo@$digest" > /dev/null &&
        docker save --output "$dir/image.tar" "$repo@$digest" &&
        HIGH_GATE=report "$scan" image "$dir/image.tar" "$dir" < /dev/null; then
        :
      else
        echo "::error::$repo:$version ($arch) failed the scan."
        status=1
      fi
      rm -f "$dir/image.tar"
      cp "$dir/summary.md" "$dir/trivy.json" "$keep/" 2> /dev/null || true
      { echo "### $repo:$version ($arch) \`$digest\`"; cat "$dir/summary.md" 2> /dev/null || echo "not scanned"; } \
        >> "$out/summary.md"
    done <<< "$entries"
  done
done
exit "$status"
