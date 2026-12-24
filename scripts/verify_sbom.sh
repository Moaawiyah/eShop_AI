#!/usr/bin/env bash
# An SBOM may be attached to a release only if it describes the published image (rel-02, ADR-0025).
#
#   REPO=ghcr.io/<owner>/<image> VERSION=1.2.3 ARCH=amd64 verify_sbom.sh <sbom.cdx.json>
#
# Reads the image config digest of linux/$ARCH from the registry through the version tag and compares
# it with the image ID Trivy recorded in the SBOM. Anything missing or different fails.
set -euo pipefail

sbom="${1:?usage: verify_sbom.sh <sbom.cdx.json>}"
repo="${REPO:?}" version="${VERSION:?}" arch="${ARCH:?}"
fail() { echo "::error::$1"; exit 1; }
raw() { docker buildx imagetools inspect "$1" --raw || fail "cannot read $1 from the registry." >&2; }
is_digest() { [[ "$1" =~ ^sha256:[0-9a-f]{64}$ ]]; }

index="$(raw "$repo:$version")"
entry="$(jq -r --arg a "$arch" \
  '[.manifests[]? | select(.platform.os == "linux" and .platform.architecture == $a) | .digest]
   | if length == 1 then .[0] else "" end' <<< "$index")"
is_digest "$entry" || fail "$repo:$version has no single linux/$arch image."
manifest="$(raw "$repo@$entry")"
published="$(jq -r '.config.digest // ""' <<< "$manifest")"
is_digest "$published" || fail "$repo@$entry names no image config."
described="$(jq -r \
  '[.metadata.component.properties[]? | select(.name == "aquasecurity:trivy:ImageID") | .value]
   | if length == 1 then .[0] else "" end' "$sbom")"
is_digest "$described" || fail "$sbom does not name the image it describes."
[ "$described" = "$published" ] || fail "$sbom describes $described, but $repo:$version ($arch) is $published: \
this run scanned a rebuilt image and kept the published one. Nothing is attached. Use the SBOMs of the run that \
published the image, or generate them from $repo@$entry (docs/releases/RELEASE_CHECKLIST.md section 3)."
echo "$sbom describes $repo:$version ($arch): $published"
