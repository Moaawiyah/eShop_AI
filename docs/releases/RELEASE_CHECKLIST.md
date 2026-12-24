# Release Checklist

Used for `v0.1.0-portfolio` (SHOP-123, Tier 1 essential release) and `v0.2.0` (SHOP-083, MVP release), and
for every later tag. The **project owner** (or the orchestrator acting on the owner's instruction) runs the
tag commands; nothing in this repository creates a tag, a release or a package on its own except the
**Images** workflow, which runs when a `v*` tag is pushed ([ADR-0025](../adr/0025-container-registry-and-image-publishing.md)).
Notes: [v0.1.0-portfolio](v0.1.0-portfolio.md), [v0.2.0](v0.2.0.md), [v0.2.1](v0.2.1.md) (its extra
steps are in section 5).

Release order: both tags point at commits on `main`. `v0.1.0-portfolio` goes first; `v0.2.0` follows on the
same or a later commit. Each tag publishes its own image tags; they never overwrite each other.

## 1. Pre-tag checks

Run these on the exact commit to be tagged (`git rev-parse origin/main`). Tick each box in the release PR or
the release record; do not tag with an unchecked box unless the exception is written down.

- [ ] **Main CI is green** on the commit: `gh run list --branch main --workflow CI --limit 3` shows
  `completed success` for the commit (all jobs, including `CI result`). A red run caused only by an
  infrastructure error (for example a Docker Hub 502) is re-run, not ignored.
- [ ] **Security is green** on the same commit (`Gitleaks`, `Gitleaks (all refs)`, `Security result`).
  The Images workflow enforces both boxes (`scripts/release_gate.py`): it publishes only if the latest run of
  `ci.yml` and of `security.yml` on `main` for exactly this commit succeeded, with `CI result`, `Security result`
  and `Gitleaks`. Missing, running, failed, cancelled or skipped is refused; pull request runs do not count.
- [ ] **Rollback is stated**: the release notes say whether the previous release can run on the new database
  schema (section 4.1), from a look at `git diff <previous tag> HEAD -- backend/migrations/versions`.
- [ ] **Zero CRITICAL** in the image scans of that run (backend and frontend; both architectures).
- [ ] **Security exceptions are unexpired**: `security/exceptions.toml` entries have `expires` dates in the
  future with margin for the release (the Security workflow fails on an expired entry; check the dates
  yourself too).
- [ ] **Image workflow dry run**: the Images workflow built and scanned both amd64 images (they gate) on a
  recent pull request, or an earlier tag. **Images are published amd64 only (arm64 deferred:
  CVE-2026-124747).** The arm64 jobs run for information only and gate nothing; no exception is used.
  Re-check the Alpine aarch64 busybox version (fix `1.37.0-r35` was x86_64 only on 2026-12-18); when it is
  fixed and the arm64 dry run shows no fixable HIGH, restore arm64 publishing by setting
  `PUBLISH_PLATFORMS: amd64 arm64` in `images.yml` (ROADMAP follow-up).
  Do not use `workflow_dispatch` on `main` as a "test": a manual run on `main` **publishes** `sha-<commit>`
  tags.
- [ ] **Fresh clone works**: clone `origin/main` into an empty directory, run `scripts/up.sh --seed`
  (use a distinct `--project`, ports and `IMAGE_TAG` if another stack is running), all six services healthy,
  `python3 scripts/smoke_stack.py --base http://127.0.0.1:<port> --backend http://127.0.0.1:<port>` prints
  `PASSED`, then `scripts/up.sh down --project <name>` (no `--purge`).
- [ ] **Docs are current**: `python3 scripts/validate_docs.py --strict` and
  `python3 -m unittest discover -s scripts/tests` pass; the release notes, `docs/ROADMAP.md`, README status
  and `docs/DEMO.md` match the tagged commit; screenshots show the current UI.
- [ ] **No secrets in artifacts**: Gitleaks passed on history; the SBOMs (`eshop-ai-*.sbom.cdx.json`, the
  `release-sbom` artifact of the Images run) were skimmed for anything that is not a package list; no `.env*` file or key is tracked
  (`git ls-files | grep -E '(^|/)\.env($|\.)' ` shows only `.env.example`).
- [ ] **Repository settings (owner, once)**: the `release` environment exists with deployment branches and
  tags limited to `main` and `v*`, and a `v*` tag ruleset limits who can create, move or delete release tags
  ([DEVELOPMENT.md section 10.3.2](../DEVELOPMENT.md)). The workflow publishes through that environment.
- [ ] **Owner acceptance**: the owner has accepted M7 (or explicitly approved the tag in writing). The
  release package does not mark M7 accepted.

## 2. Tag commands

Plain text for the person who publishes. Push a tag only after the `main` runs of CI and Security for the
commit have finished: the workflow does not wait for them. If it refused because a run was still going, wait and
use *Re-run failed jobs* on the Images run (within three days, while the scanned image archives are kept).
Replace `<sha>` with the checked commit. Annotated tags, created on a
commit that is on `main`; the Images workflow refuses a tag whose commit is not an ancestor of `origin/main`.

```text
git fetch origin
git switch --detach <sha>
git tag -a v0.1.0-portfolio -m "eShop_AI v0.1.0-portfolio: essential portfolio release"
git push origin v0.1.0-portfolio
gh run watch --exit-status $(gh run list --workflow Images --limit 1 --json databaseId --jq '.[0].databaseId')

# after the Images run succeeded and the checks in section 3 passed:
git tag -a v0.2.0 -m "eShop_AI v0.2.0: MVP"
git push origin v0.2.0
```

Create the GitHub releases (the notes come from this directory). The workflow's `release-sbom` job attaches the
SBOMs **only if the release already exists when it runs**; otherwise it prints a notice and keeps the
`release-sbom` artifact. So create the release right after pushing the tag, and if the notice appeared, attach
the SBOMs by hand (commands below).

```text
gh release create v0.1.0-portfolio --title "v0.1.0-portfolio" --notes-file docs/releases/v0.1.0-portfolio.md --verify-tag
gh release create v0.2.0 --title "v0.2.0 MVP" --notes-file docs/releases/v0.2.0.md --verify-tag

# only when the SBOM job ran before the release existed:
gh run download <images-run-id> --name release-sbom --dir /tmp/release-sbom
gh release upload v0.2.0 /tmp/release-sbom/*.json
```

## 3. Post-publish checks

- [ ] **Images workflow succeeded** for the tag (plan, four scan jobs, two publish jobs, manifest, SBOM).
- [ ] **Packages exist and are public**: `ghcr.io/moaawiyah/eshop-ai-backend` and `eshop-ai-frontend` with the
  tags `0.1.0-portfolio` (or `0.2.0`) and `sha-<commit>`. GHCR packages are private by default on first
  publish: set each package to **public** and link it to the repository (package settings; owner action).
- [ ] **Anonymous pull works**: `docker logout ghcr.io; docker pull ghcr.io/moaawiyah/eshop-ai-backend:<version>`.
- [ ] **Digests recorded**: `docker buildx imagetools inspect ghcr.io/moaawiyah/eshop-ai-backend:<version>`
  (both architectures present); copy the index digests into the release notes or the release record.
- [ ] **SBOM assets attached** to the GitHub release (backend and frontend, CycloneDX JSON). The job attaches
  them only if each one names the published image (`scripts/verify_sbom.sh`). It fails when a second version
  tag is put on an already published commit (the rebuilt scan is not the published image): attach the SBOMs of
  the release that published the images, after checking each file with
  `REPO=ghcr.io/moaawiyah/eshop-ai-<image> VERSION=<version> ARCH=amd64 scripts/verify_sbom.sh <file>`. If
  those files are gone, generate one from the published digest: `docker pull <repo>@<digest>`,
  `docker save --output image.tar <repo>@<digest>`, `scripts/trivy_scan.sh image image.tar out`, then verify
  `out/sbom.cdx.json`.
- [ ] **Release notes published**, the "images" section of the notes no longer says "published on tag", and
  the notes link to the exact commit.
- [ ] **Smoke test the published images**: run the stack with `IMAGE_TAG=<version>` against the pulled images
  (a fresh clone, `scripts/up.sh --no-build --seed`; `compose.yaml` names the images
  `eshop-ai-backend:${IMAGE_TAG}`, so retag the pulled images locally or rebuild).
- [ ] ROADMAP status for SHOP-123 / SHOP-083 updated to Done with the tag, in a follow-up pull request.

## 4. Rollback

Image tags are **immutable by workflow policy**: `scripts/publish_images.sh` never overwrites `sha-<commit>`
or `<version>`. The registry itself does not enforce this, so package write access stays with the owner.
Prefer rolling forward.

| Situation | Action |
|---|---|
| Problem found **before** the tag is pushed | Fix on a branch, merge, re-run section 1. Nothing to undo. |
| Tag pushed, Images workflow **failed before publishing** | Delete the tag (`git push --delete origin <tag>` and `git tag -d <tag>`), fix, tag again. No version package exists, so reusing the version is safe. Orphaned `sha-<commit>` and `sha-<commit>-<arch>` package versions from the failed run stay (tags are never overwritten); a rerun on the same commit keeps a complete earlier publish and only adds the version tag. |
| Images run **failed after pushing `sha-<commit>-<arch>` but before `sha-<commit>`** | Delete the partial package versions in the GHCR UI (owner action) before re-running; the script refuses to reuse them. |
| Images **published**, defect found | **Roll forward**: fix on `main`, release the next patch version (for example `v0.2.1`). Mark the bad GitHub release as a pre-release or edit its notes with a warning that names the fixed version. Do not reuse the version number. |
| A published image must not be used (security issue) | Roll forward as above, and additionally delete the affected package **version** in the GHCR UI (owner action), keep the git tag so history stays honest, and record the reason in the release notes. |
| Wrong release notes only | Edit the release (`gh release edit`); no tag change. |
| Local stack rollback for a user | Section 4.1. Do **not** use `scripts/up.sh` or a plain `docker compose up` with the older release. |

Never force-push or move a tag that has been published. Moving a tag changes what `git checkout` and the
Images workflow mean for everyone who already saw it.

### 4.1 Rolling back a local stack

Before **every** upgrade, take a backup from the running stack (`eshop` is the default `POSTGRES_DB`; keep the
file outside the repository, it holds the account data):

```bash
docker compose -p <name> exec -T postgres pg_dump -U postgres -Fc eshop > ../eshop-before-upgrade.dump
```

**Rollback** runs the older application on the newer database schema. The one-shot `migrate` service of the
older image does not know the newer revision: it exits with `Can't locate revision identified by '0024'`, and
because `backend` and `worker` wait for it, a plain `up` leaves the store down. Start only the application
services, without their dependencies (read these commands before switching: the older checkout has its own,
older copy of this file):

```bash
git switch --detach v<previous>
export IMAGE_TAG=<previous>                      # for example 0.2.0
for image in backend frontend; do                # published images; or `docker compose -p <name> build`
  docker pull ghcr.io/moaawiyah/eshop-ai-$image:$IMAGE_TAG
  docker tag ghcr.io/moaawiyah/eshop-ai-$image:$IMAGE_TAG eshop-ai-$image:$IMAGE_TAG
done
docker compose -p <name> up -d --no-deps --no-build --wait backend worker frontend
python3 scripts/smoke_stack.py --base http://127.0.0.1:<port> --backend http://127.0.0.1:<backend port>
```

Add `--env-file <file>` (and `export ESHOP_ENV_FILE=<file>`) if the stack does not use `.env`. PostgreSQL, Redis,
the volumes and signed-in sessions are untouched. While rolled back, start the stack again after a
`docker compose down` with `up -d --no-build --wait postgres redis mailpit` (leave out `mailpit` if it was off)
and then the `--no-deps` command above; `down` removes Redis, which keeps sessions in memory only, so users
sign in again (orders and carts stay). **Roll forward** with `git switch --detach v<new>`, `export IMAGE_TAG=<new>` and
`docker compose -p <name> up -d --no-build --wait` (the newer images pulled and tagged the same way).

**When a rollback is not safe.** The command above is safe only if every migration between the two releases is
additive (new tables, new nullable or defaulted columns, new indexes). It is **not safe** after a migration that
drops or renames something the older code reads or writes, changes a type, adds a constraint or a required
column the older code does not fill, rewrites data, or lets the newer release store values the older one cannot
read. `--no-deps` would start the old application anyway, so decide from the migrations first
(`git diff v<previous> v<new> -- backend/migrations/versions`, and the release notes). Then either **roll
forward** with a fix (preferred; `alembic downgrade` across releases is not tested), or **restore the backup**
taken before the upgrade. Restoring **deletes everything written since that backup**, orders and accounts
included; it also ends all sessions, because their user IDs may be issued again:

```bash
git switch --detach v<previous> && export IMAGE_TAG=<previous>     # images pulled and tagged as above
docker compose -p <name> stop frontend backend worker
docker compose -p <name> exec -T postgres dropdb -U postgres --force eshop
docker compose -p <name> exec -T postgres pg_restore -U postgres --create --exit-on-error -d postgres \
  < ../eshop-before-upgrade.dump
docker compose -p <name> rm --stop --force --volumes redis          # sessions and rate-limit counters only
docker compose -p <name> up -d --no-build --wait
```

Product images ingested into the media volume are not part of the database backup; they are left in place.

| Upgrade | Migrations | Rollback |
|---|---|---|
| 0.2.0 to 0.2.1 | `0024`: one nullable column (`price_history.actor_user_id`) and its foreign key | Safe with the `--no-deps` command (rehearsed with the published images, 2026-12-24) |

## 5. v0.2.1 (published on 2026-12-19)

Kept as the record of the extra steps. All of them were done; the results are in [v0.2.1.md](v0.2.1.md) and in the
M7 acceptance record of the [ROADMAP](../ROADMAP.md).

Sections 1 to 4 apply with `v0.2.1`. `v0.1.0-portfolio` and `v0.2.0` are not moved, deleted or republished.
In addition:

Before the tag:

- [ ] Pull requests #157, #158 and the pre-release maintenance are merged to `main`, in this order, and section 1 was run on the
  resulting commit. A green run on a pull request does not replace the run on `main`.
- [ ] The owner approved this tag in writing (2026-12-19). By the owner's instruction the final M7 acceptance is
  recorded in ROADMAP, `README.md` and `CLAUDE.md` after publication, in a follow-up pull request.
- [ ] `v0.2.1.md` no longer says "proposed", and it names the validated commit. The tagged commit may add only
  documents to it.
- [ ] `PUBLISH_PLATFORMS` in `images.yml` is still `amd64`. ARM64 stays unpublished until its scan passes the
  existing policy (CVE-2026-124747); no exception is added for it.
- [ ] Migration `0024` was applied to a copy of a v0.2.0 database, and a database backup exists wherever data
  matters.

Tag and release:

```text
git fetch origin
git switch --detach <sha>
git tag -a v0.2.1 -m "eShop_AI v0.2.1: audit fixes"
git push origin v0.2.1
gh release create v0.2.1 --title "v0.2.1" --notes-file docs/releases/v0.2.1.md --verify-tag
```

After publishing:

- [ ] The tags `v0.1.0-portfolio` and `v0.2.0` and their image digests are unchanged.
- [ ] An upgrade from the published `0.2.0` images to `0.2.1` on a seeded database works, and an existing session
  stays signed in.

Rollback: run the `0.2.0` images on the migrated database with the commands of section 4.1 (`--no-deps`; the
`0.2.0` migration service fails on revision `0024`). No downgrade is needed, because v0.2.0 ignores the new
column. While v0.2.0 runs, the defects fixed in v0.2.1 are back.
