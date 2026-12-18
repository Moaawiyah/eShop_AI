#!/usr/bin/env bash
# Tag logic of the image publish jobs (SHOP-080, ADR-0025). Called by .github/workflows/images.yml.
#
#   publish_images.sh arch      push the scanned local image as <repo>:sha-<commit>-<arch>
#   publish_images.sh manifest  create <repo>:sha-<commit> and, for a release, <repo>:<version>
#
# Environment: REPO (ghcr.io/<owner>/<image>), SHA, ARCH (arch), LOCAL_IMAGE (arch), VERSION (optional),
# ARCHES (manifest; space-separated published architectures, default "amd64 arm64"). With one architecture
# the commit tag is a plain tag on that architecture's image (same digest as the scanned image, no index);
# with several it is a multi-arch index.
# Rules: published tags are immutable. A tag that already exists is never overwritten; a rerun that finds
# a complete earlier publish of the same commit keeps it and only adds the missing version tag.
set -euo pipefail

repo="${REPO:?}"
sha="${SHA:?}"
mode="${1:?usage: publish_images.sh arch|manifest}"
commit_tag="sha-$sha"

exists() { docker buildx imagetools inspect "$repo:$1" > /dev/null 2>&1; }
digest() { docker buildx imagetools inspect "$repo:$1" --format '{{.Manifest.Digest}}'; }
summary() { [ -z "${GITHUB_STEP_SUMMARY:-}" ] || echo "$1" >> "$GITHUB_STEP_SUMMARY"; }

case "$mode" in
  arch)
    arch="${ARCH:?}"
    tag="$commit_tag-$arch"
    if exists "$tag"; then
      if exists "$commit_tag"; then
        echo "$repo:$tag belongs to a complete earlier publish of this commit; keeping it."
        exit 0
      fi
      echo "::error::$repo:$tag already exists without $repo:$commit_tag (partial earlier publish). Published tags are immutable; delete that package version and re-run."
      exit 1
    fi
    docker tag "${LOCAL_IMAGE:?}" "$repo:$tag"
    docker push --quiet "$repo:$tag"
    ;;
  manifest)
    read -r -a arches <<< "${ARCHES:-amd64 arm64}"
    sources=()
    for arch in "${arches[@]}"; do sources+=("$repo:$commit_tag-$arch"); done
    if exists "$commit_tag"; then
      # The existing tag must be exactly the architecture images that exist.
      if [ "${#arches[@]}" -eq 1 ]; then
        have="$(digest "$commit_tag")"
        want="$(digest "$commit_tag-${arches[0]}")" || { echo "::error::$repo:$commit_tag-${arches[0]} is missing."; exit 1; }
        [ "$have" = "$want" ] \
          || { echo "::error::$repo:$commit_tag does not match the ${arches[0]} image; tags are immutable, not touching it."; exit 1; }
      else
        listed="$(docker buildx imagetools inspect "$repo:$commit_tag" --format '{{json .Manifest.Manifests}}')"
        for arch in "${arches[@]}"; do
          want="$(digest "$commit_tag-$arch")" || { echo "::error::$repo:$commit_tag-$arch is missing."; exit 1; }
          case "$listed" in
            *"$want"*) ;;
            *) echo "::error::$repo:$commit_tag does not match the $arch image; tags are immutable, not touching it."; exit 1 ;;
          esac
        done
      fi
      echo "$repo:$commit_tag already exists with the same images; keeping it."
    else
      docker buildx imagetools create --tag "$repo:$commit_tag" "${sources[@]}"
    fi
    target="$(digest "$commit_tag")"
    if [ -n "${VERSION:-}" ]; then
      if exists "$VERSION"; then
        if [ "$(digest "$VERSION")" != "$target" ]; then
          echo "::error::$repo:$VERSION already exists with a different image; published tags are immutable."
          exit 1
        fi
        echo "$repo:$VERSION already points at this image."
      else
        docker buildx imagetools create --tag "$repo:$VERSION" "$repo@$target"
      fi
    fi
    summary "- \`$repo:$commit_tag\` \`$target\`${VERSION:+ and \`$repo:$VERSION\`}"
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
