#!/usr/bin/env bash
# Tag logic of the image publish jobs (SHOP-080, ADR-0025). Called by .github/workflows/images.yml.
#
#   publish_images.sh arch      push the scanned local image as <repo>:sha-<commit>-<arch>
#   publish_images.sh manifest  create <repo>:sha-<commit> and, for a release, <repo>:<version>
#
# Environment: REPO (ghcr.io/<owner>/<image>), SHA, ARCH (arch), LOCAL_IMAGE (arch), VERSION (optional),
# ARCHES (manifest; space-separated published architectures, default "amd64 arm64"). The commit tag and the
# version tag are always an image index whose entries are exactly the scanned per-architecture digests: one
# entry for amd64 only, several otherwise. (buildx makes a one-entry OCI index even from one source, so a
# "plain" tag was never reproducible; verifying the index entries is the "published is scanned" check.)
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
    # A tag is acceptable only if it is an index listing exactly the expected architecture digests: every
    # expected digest is present and non-empty, and there are no extra entries. The entries are content
    # digests of the scanned images, so their platforms are the scanned images' own platforms.
    verify_index() {
      local tag="$1" listed want count
      listed="$(docker buildx imagetools inspect "$repo:$tag" --format '{{json .Manifest.Manifests}}')" || listed=""
      [ -n "$listed" ] || fail "$repo:$tag lists no images."
      for arch in "${arches[@]}"; do
        need_digest "$commit_tag-$arch"; want="$DIGEST"
        case "$listed" in
          *"$want"*) ;;
          *) fail "$repo:$tag does not list the $arch image $want; tags are immutable, not touching it." ;;
        esac
      done
      count="$(printf '%s' "$listed" | grep -o '"digest"' | wc -l | tr -d ' ')"
      [ "$count" -eq "${#arches[@]}" ] || fail "$repo:$tag lists $count images, expected ${#arches[@]}."
    }
    if exists "$commit_tag"; then
      verify_index "$commit_tag"
      echo "$repo:$commit_tag already exists with the same images; keeping it."
    else
      docker buildx imagetools create --tag "$repo:$commit_tag" "${sources[@]}"
      verify_index "$commit_tag" # fail closed if the created tag is not exactly what was scanned and pushed
    fi
    need_digest "$commit_tag"; target="$DIGEST"
    if [ -n "${VERSION:-}" ]; then
      if exists "$VERSION"; then
        verify_index "$VERSION"
        need_digest "$VERSION"
        [ "$DIGEST" = "$target" ] || fail "$repo:$VERSION already exists with a different image; published tags are immutable."
        echo "$repo:$VERSION already points at this image."
      else
        # Same sources, same index: the digest equals the commit tag's, which is asserted below.
        docker buildx imagetools create --tag "$repo:$VERSION" "${sources[@]}"
        verify_index "$VERSION"
        need_digest "$VERSION"
        [ "$DIGEST" = "$target" ] || fail "$repo:$VERSION was created with a different digest ($DIGEST, expected $target)."
      fi
    fi
    summary "- \`$repo:$commit_tag\` \`$target\`${VERSION:+ and \`$repo:$VERSION\`}"
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
