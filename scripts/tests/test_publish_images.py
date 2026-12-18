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
    # The real tool builds an OCI index even from one source: one entry per source, digest of the index.
    tag="$5"; shift 5
    ids=""; list=""
    for s in "$@"; do
      d="$(cat "$reg/${s//\//_}")"; ids="$ids-$d"
      list="${list:+$list,}{\"digest\":\"$d\"}"
    done
    digest="sha256:index$(echo "$ids" | tr -c 'a-z0-9\n' '-')"
    # Failure simulations: an entry with another digest, an extra entry, a version index that differs.
    if [ "${STUB_WRONG_ENTRY:-}" = 1 ]; then list='{"digest":"sha256:other"}'; fi
    if [ "${STUB_EXTRA_ENTRY:-}" = 1 ]; then list="$list,{\"digest\":\"sha256:extra\"}"; fi
    if [ "${STUB_VERSION_DIFFERS:-}" = 1 ] && [[ "$tag" != *:sha-* ]]; then digest="sha256:different-index"; fi
    echo "$digest" > "$reg/${tag//\//_}"
    echo "[$list]" > "$reg/${tag//\//_}.list" ;;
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

    def index(self, *digests: str) -> str:
        return "[" + ",".join(f'{{"digest":"{d}"}}' for d in digests) + "]"

    def tag_list(self, tag: str) -> str:
        return (self.reg / (f"{REPO}:{tag}".replace("/", "_") + ".list")).read_text()

    def two_arches(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}-arm64", "sha256:arm")

    def test_multi_arch_creates_commit_and_version_indexes(self) -> None:
        self.two_arches()
        result = self.run_script("manifest", VERSION="1.2.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tag_list(f"sha-{SHA}"), self.index("sha256:amd", "sha256:arm") + "\n")
        self.assertEqual(self.tag_list("1.2.3"), self.tag_list(f"sha-{SHA}"))

    def test_amd64_only_creates_one_entry_indexes_with_the_scanned_digest(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        result = self.run_script("manifest", VERSION="0.1.0", ARCHES="amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tag_list(f"sha-{SHA}"), self.index("sha256:amd") + "\n")
        self.assertEqual(self.tag_list("0.1.0"), self.index("sha256:amd") + "\n")
        commit = (self.reg / f"{REPO}:sha-{SHA}".replace("/", "_")).read_text().strip()
        version = (self.reg / f"{REPO}:0.1.0".replace("/", "_")).read_text().strip()
        self.assertEqual(commit, version)  # the version tag is the very same index
        self.assertNotEqual(commit, "sha256:amd")  # an index, not the image manifest
        self.assertNotIn("arm64", self.calls())

    def test_a_rerun_with_a_complete_earlier_publish_keeps_the_tags(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd"))
        result = self.run_script("manifest", ARCHES="amd64")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--tag", self.calls())

    def test_the_version_is_added_to_an_existing_commit_index(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.run_script("manifest", ARCHES="amd64")  # earlier manual run on main: commit tag only
        before = self.calls().count("--tag")
        result = self.run_script("manifest", ARCHES="amd64", VERSION="0.1.0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls().count("--tag") - before, 1)  # only the version tag was created
        self.assertEqual(self.tag_list("0.1.0"), self.tag_list(f"sha-{SHA}"))

    def test_an_existing_index_with_a_different_digest_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:other"))
        result = self.run_script("manifest", ARCHES="amd64")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not list the amd64 image", result.stdout)

    def test_an_existing_index_with_an_extra_entry_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd", "sha256:x"))
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)

    def test_a_created_index_that_is_wrong_fails_closed(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        for flag in ("STUB_WRONG_ENTRY", "STUB_EXTRA_ENTRY"):
            result = self.run_script("manifest", ARCHES="amd64", **{flag: "1"})
            self.assertNotEqual(result.returncode, 0, flag)
            self.assertIn("::error::", result.stdout)
            (self.reg / f"{REPO}:sha-{SHA}".replace("/", "_")).unlink(missing_ok=True)

    def test_a_version_index_with_another_digest_fails_closed(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd"))
        result = self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0", STUB_VERSION_DIFFERS="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("different digest", result.stdout)

    def test_an_existing_version_tag_is_never_replaced(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd"))
        self.put("1.2.3", "sha256:different", self.index("sha256:amd"))
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.2.3").returncode, 0)
        self.put("1.2.3", "sha256:idx", self.index("sha256:amd"))  # the same index: nothing to do
        self.assertEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.2.3").returncode, 0)
        self.assertNotIn(f"--tag {REPO}:1.2.3", self.calls())

    def test_a_missing_arch_image_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")  # no arm64 tag in the registry
        self.assertEqual(self.run_script("manifest", ARCHES="amd64").returncode, 0)
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64 arm64").returncode, 0)

    def test_empty_digests_never_compare_equal(self) -> None:
        self.two_arches()
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd", "sha256:arm"))
        self.assertEqual(self.run_script("manifest", ARCHES="amd64 arm64").returncode, 0)
        for arches, empty in (("amd64", f"sha-{SHA}-amd64"), ("amd64 arm64", f"sha-{SHA}-arm64"),
                              ("amd64", f"eshop-ai-backend:sha-{SHA}"), ("amd64 arm64", f"eshop-ai-backend:sha-{SHA}")):
            result = self.run_script("manifest", ARCHES=arches, STUB_EMPTY=empty)
            self.assertNotEqual(result.returncode, 0, f"{arches} / {empty}")
            self.assertIn("::error::", result.stdout)

    def test_empty_version_digest_fails(self) -> None:
        self.put(f"sha-{SHA}-amd64", "sha256:amd")
        self.put(f"sha-{SHA}", "sha256:idx", self.index("sha256:amd"))
        self.put("1.0.0", "sha256:idx", self.index("sha256:amd"))
        self.assertEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0").returncode, 0)
        self.assertNotEqual(self.run_script("manifest", ARCHES="amd64", VERSION="1.0.0", STUB_EMPTY=":1.0.0").returncode, 0)

    def test_unknown_mode_is_rejected(self) -> None:
        self.assertEqual(self.run_script("nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
