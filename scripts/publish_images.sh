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
fail() { echo "::error::$1"; exit 1; }
# Sets DIGEST to the digest of a tag; fails (with a clear error, in this shell so that it is printed) when
# the tag is missing or the digest is empty. Never call it inside $(...).
need_digest() {
  DIGEST="$(digest "$1")" || fail "$repo:$1 is missing."
  [ -n "$DIGEST" ] || fail "$repo:$1 has an empty digest."
}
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
    # The commit tag must be exactly the architecture images that exist: with one architecture the same
    # digest, with several an index that lists exactly their digests. Empty digests never match.
    verify_commit_tag() {
      local have want listed count
      if [ "${#arches[@]}" -eq 1 ]; then
        need_digest "$commit_tag"; have="$DIGEST"
        need_digest "$commit_tag-${arches[0]}"; want="$DIGEST"
        [ "$have" = "$want" ] \
          || fail "$repo:$commit_tag ($have) is not the ${arches[0]} image ($want); tags are immutable, not touching it."
      else
        listed="$(docker buildx imagetools inspect "$repo:$commit_tag" --format '{{json .Manifest.Manifests}}')" || listed=""
        [ -n "$listed" ] || fail "$repo:$commit_tag lists no images."
        for arch in "${arches[@]}"; do
          need_digest "$commit_tag-$arch"; want="$DIGEST"
          case "$listed" in
            *"$want"*) ;;
            *) fail "$repo:$commit_tag does not list the $arch image; tags are immutable, not touching it." ;;
          esac
        done
        count="$(printf '%s' "$listed" | grep -o '"digest"' | wc -l | tr -d ' ')"
        [ "$count" -eq "${#arches[@]}" ] || fail "$repo:$commit_tag lists $count images, expected ${#arches[@]}."
      fi
    }
    if exists "$commit_tag"; then
      verify_commit_tag
      echo "$repo:$commit_tag already exists with the same images; keeping it."
    else
      docker buildx imagetools create --tag "$repo:$commit_tag" "${sources[@]}"
      verify_commit_tag # fail closed if the created tag is not exactly what was scanned and pushed
    fi
    need_digest "$commit_tag"; target="$DIGEST"
    if [ -n "${VERSION:-}" ]; then
      if exists "$VERSION"; then
        need_digest "$VERSION"
        [ "$DIGEST" = "$target" ] || fail "$repo:$VERSION already exists with a different image; published tags are immutable."
        echo "$repo:$VERSION already points at this image."
      else
        docker buildx imagetools create --tag "$repo:$VERSION" "$repo@$target"
        need_digest "$VERSION"
        [ "$DIGEST" = "$target" ] || fail "$repo:$VERSION was created with a different digest."
      fi
    fi
    summary "- \`$repo:$commit_tag\` \`$target\`${VERSION:+ and \`$repo:$VERSION\`}"
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
