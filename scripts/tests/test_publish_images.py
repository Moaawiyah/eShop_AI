"""Tag immutability of scripts/publish_images.sh (SHOP-080), with a stub `docker` and no registry."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "publish_images.sh"
REPO = "ghcr.io/owner/eshop-ai-backend"
SHA = "a" * 40
# Stub: the "registry" is a directory with one file per reference holding its digest (or manifest list).
STUB = r"""#!/usr/bin/env bash
set -eu
reg="$STUB_REGISTRY"
echo "$*" >> "$reg/.calls"
case "$1 $2 $3" in
  "buildx imagetools inspect")
    ref="$4"; [ -f "$reg/${ref//\//_}" ] || exit 1
    if [ "${5:-}" = "--format" ]; then
      # Simulates an inspect that succeeds but prints nothing.
      if [ -n "${STUB_EMPTY:-}" ] && [[ "$ref" == *"$STUB_EMPTY"* ]]; then exit 0; fi
      case "$6" in
        *json*) cat "$reg/${ref//\//_}.list" ;;
        *) cat "$reg/${ref//\//_}" ;;
      esac
    fi ;;
  "buildx imagetools create")
    tag="$5"; src="$6"
    digest="sha256:created-$(echo "$tag" | tr -c 'a-z0-9\n' '-')"
    case "$src" in *@sha256:*) digest="${src#*@}" ;; esac
    # One source that is a tag: a plain tag on the same image (the real tool copies the manifest).
    if [ -z "${7:-}" ] && [ -f "$reg/${src//\//_}" ]; then digest="$(cat "$reg/${src//\//_}")"; fi
    # Simulates a create that wraps the image in an index: a different digest than the scanned image.
    if [ "${STUB_WRAP:-}" = 1 ]; then digest="sha256:wrapped-in-index"; fi
    echo "$digest" > "$reg/${tag//\//_}"
    echo "[{\"digest\":\"$(cat "$reg/${6//\//_}" 2>/dev/null)\"},{\"digest\":\"$(cat "$reg/${7//\//_}" 2>/dev/null)\"}]" > "$reg/${tag//\//_}.list" ;;
  "tag "*|"push "*) : ;;
  *) : ;;
esac
"""


class PublishImagesTests(unittest.TestCase):
    def setUp(self) -> None:
        if not shutil.which("bash"):
            self.skipTest("needs bash")
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = Path(self.tmp.name) / "registry"
        self.reg.mkdir()
        bin_dir = Path(self.tmp.name) / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(STUB, encoding="utf-8")
        (bin_dir / "docker").chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STUB_REGISTRY": str(self.reg),
                    "REPO": REPO, "SHA": SHA}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def put(self, tag: str, digest: str, manifests: str = "") -> None:
        name = f"{REPO}:{tag}".replace("/", "_")
        (self.reg / name).write_text(digest, encoding="utf-8")
        (self.reg / f"{name}.list").write_text(manifests, encoding="utf-8")

    def run_script(self, mode: str, **extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(SCRIPT), mode], env={**self.env, **extra}, capture_output=True, text=True)

    def calls(self) -> str:
        path = self.reg / ".calls"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_arch_pushes_a_new_tag(self) -> None:
        result = self.run_script("arch", ARCH="amd64", LOCAL_IMAGE="scan-backend:x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"push --quiet {REPO}:sha-{SHA}-amd64", self.calls())

    def test_arch_never_overwrites_a_partial_earlier_publish(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:old")
        result = self.run_script("arch", ARCH="amd64", LOCAL_IMAGE="scan-backend:x")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("push", self.calls())

    def test_arch_keeps_a_complete_earlier_publish(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:old")
        self.put(f"sha-{SHA}", "sha256:list")
        result = self.run_script("arch", ARCH="amd64", LOCAL_IMAGE="scan-backend:x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("push", self.calls())

    def test_manifest_creates_commit_and_version_tags(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        result = self.run_script("manifest", VERSION="1.2.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"--tag {REPO}:sha-{SHA} ", self.calls())
        self.assertIn(f"--tag {REPO}:1.2.3 {REPO}@", self.calls())

    def test_dispatch_then_tag_on_the_same_commit_adds_only_the_version(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        self.put(f"sha-{SHA}", "sha256:list", '[{"digest":"sha256:amd"},{"digest":"sha256:arm"}]')
        result = self.run_script("manifest", VERSION="1.2.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(f"--tag {REPO}:sha-{SHA} ", self.calls())
        self.assertIn(f"--tag {REPO}:1.2.3 {REPO}@sha256:list", self.calls())

    def test_manifest_fails_when_the_commit_tag_references_other_images(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        self.put(f"sha-{SHA}", "sha256:list", '[{"digest":"sha256:amd"},{"digest":"sha256:other"}]')
        self.assertNotEqual(self.run_script("manifest").returncode, 0)

    def test_an_existing_version_tag_is_never_replaced(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        self.put(f"sha-{SHA}", "sha256:list", '[{"digest":"sha256:amd"},{"digest":"sha256:arm"}]')
        self.put("1.2.3", "sha256:different")
        self.assertNotEqual(self.run_script("manifest", VERSION="1.2.3").returncode, 0)
        self.put("1.2.3", "sha256:list")  # same image: nothing to do, no failure
        self.assertEqual(self.run_script("manifest", VERSION="1.2.3").returncode, 0)
        self.assertNotIn(f"--tag {REPO}:1.2.3", self.calls())

    def test_amd64_only_manifest_is_a_plain_tag_on_the_scanned_image(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        result = self.run_script("manifest", VERSION="0.2.0", ARCHES="amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"--tag {REPO}:sha-{SHA} {REPO}:sha-{SHA}-amd64\n", self.calls())
        self.assertNotIn("arm64", self.calls())
        self.assertEqual((self.reg / f"{REPO}:sha-{SHA}".replace("/", "_")).read_text().strip(), "sha256:amd")
        self.assertIn(f"--tag {REPO}:0.2.0 {REPO}@sha256:amd", self.calls())

    def test_amd64_only_rerun_keeps_a_complete_publish_and_rejects_a_mismatch(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:amd")
        self.assertEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)
        self.assertNotIn(f"--tag {REPO}:sha-{SHA} ", self.calls())
        self.put(f"sha-{SHA}", "sha256:other")
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)

    def test_amd64_only_never_needs_the_arm64_tag(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")  # no arm64 tag in the registry
        self.assertEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64 arm64").returncode, 0)

    def test_empty_digests_never_compare_equal(self) -> None:
        # Existing commit tag, inspect prints nothing for it: single and multi-arch both fail.
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        self.put(f"sha-{SHA}", "sha256:amd", '[{"digest":"sha256:amd"},{"digest":"sha256:arm"}]')
        self.assertEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)
        for arches in ("amd64", "amd64 arm64"):
            for empty in (f"sha-{SHA}-amd64", f"eshop-ai-backend:sha-{SHA}", f"sha-{SHA}-arm64"):
                if arches == "amd64" and empty.endswith("arm64"):
                    continue
                result = self.run_script("manifest", ARCHES=arches, STUB_EMPTY=empty)
                self.assertNotEqual(result.returncode, 0, f"{arches} / {empty}")
                self.assertIn("::error::", result.stdout)

    def test_empty_version_digest_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:amd")
        self.put("1.0.0", "sha256:amd")
        self.assertEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0").returncode, 0)
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0", STUB_EMPTY=":1.0.0").returncode, 0)

    def test_a_created_tag_that_is_not_the_scanned_image_fails_closed(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        result = self.run_script("manifest", ARCHES="amd64", STUB_WRAP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not the amd64 image", result.stdout)

    def test_a_version_tag_created_with_another_digest_fails_closed(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:amd")  # complete earlier publish, so only the version is created
        result = self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0", STUB_WRAP="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("different digest", result.stdout)

    def test_an_index_listing_extra_images_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")
        self.put(f"sha-{SHA}", "sha256:list", '[{"digest":"sha256:amd"},{"digest":"sha256:arm"},{"digest":"sha256:x"}]')
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64 arm64").returncode, 0)

    def test_unknown_mode_is_rejected(self) -> None:
        self.assertEqual(self.run_script("nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
