# ADR-0025: Container Registry and Image Publishing

| Field | Value |
|---|---|
| Status | Accepted |
| Date | 2026-12-17 |
| Deciders | Project owner (M7 direction: prefer GHCR if free), accepted 2026-12-18 |
| Jira | SHOP-080 |

## Context

M7 needs a registry for the backend and frontend images so releases (SHOP-083) can be pulled and the
M8 Helm and Argo CD work can deploy immutable tags (ADR-0008, ARCHITECTURE section 10.3). The owner
approved publishing only within a scope that incurs no charges. The repository is public (UD-11). The
cloud container platform and Amazon ECR are deferred until the cost evaluation (ADR-0006, SHOP-088).

## Decision

Publish to the **GitHub Container Registry (GHCR)**, `ghcr.io/moaawiyah/eshop-ai-backend` and
`ghcr.io/moaawiyah/eshop-ai-frontend`, from GitHub Actions with the job's `GITHUB_TOKEN`.

- **Cost: $0.** GitHub Docs ("About billing for GitHub Packages"): usage is free for public packages,
  data transfer in is free, and Container registry storage and bandwidth are currently free (one month
  notice before any change). No account, subscription or secret beyond `GITHUB_TOKEN` is needed.
- **When:** only on version tags (`v*`, semantic versions) and manual runs of `images.yml` on `main` or
  a version tag. Pull requests and `main` pushes build and scan (`security.yml`) but never push.
- **Permission:** `packages: write` exists only on the publish jobs. No long-lived registry credential.
- **Immutability:** the commit tag `sha-<commit>` and the version tag `<version>` are created once and
  never overwritten (the workflow fails if the tag exists with a different image; a complete earlier publish
  of the same commit is kept). Only commits on `main` are published, through the `release` environment. There is no `latest` tag. Deployments pin
  the digest or the commit tag.
- **Same image as scanned:** each architecture is built once, scanned by Trivy (CRITICAL always blocks;
  fixable HIGH blocks) with a CycloneDX SBOM, saved as an archive and published from that archive; the
  publish job checks the image ID. The multi-arch tag is a manifest list over the two scanned images.
- **Architectures:** `linux/amd64` and `linux/arm64`, each built natively (`ubuntu-latest` and
  `ubuntu-24.04-arm`, free for public repositories), so no QEMU emulation and no extra run time.
- **SBOMs:** attached to the GitHub release as CycloneDX files when the release exists, and always kept
  as the `release-sbom` workflow artifact.
- The workflow never creates tags or releases; the release batch (SHOP-083) does.

## Alternatives Considered

| Alternative | Reason not chosen |
|---|---|
| Amazon ECR | Paid beyond the free tier, needs an AWS account and OIDC role; deferred to the cloud milestones (ADR-0006) |
| Docker Hub | Pull-rate limits, separate credentials, no tie to repository permissions |
| Publish on every `main` push | Owner scope: release-only publishing keeps packages and storage minimal |
| Single-arch only | arm64 is free and native on public repositories; keeps Apple Silicon and Graviton options open |
| QEMU multi-arch build | Slow and a different build than the scanned one |

## Consequences

**Positive**

- $0, no new credential, one trust boundary (GitHub), and the same registry can feed the kind cluster in M8.
- Published bytes are exactly the scanned bytes; tags are traceable to a commit.

**Negative**

- GHCR tag immutability is enforced by the workflow, not by the registry; a maintainer with package
  write access could still overwrite a tag by hand.
- A new package is private unless it is linked to the public repository; the first publish (SHOP-083)
  must confirm that the packages are public. Private package quota would still be free below 500 MB.
- GitHub could change the Container registry billing policy; the cost is re-checked at each release.
- Images are not signed yet (cosign or attestations are future work).

## Related Requirements and Tasks

- Requirements: FR-DEV-007, AC-054, NFR-TST-001 (indirect), PRD section 15 (cost)
- Tasks: SHOP-080, SHOP-079, SHOP-083
- Documents: `docs/ARCHITECTURE.md` section 10.6, `docs/DEVELOPMENT.md` section 10.3.2, `docs/SECURITY.md` section 15

## Amendment 2026-12-18: amd64-only publishing (SHOP-083)

Status of the amendment: temporary, owner-approved.

- Alpine v3.24 aarch64 still ships busybox 1.37.0-r32. The fix for CVE-2026-124747 (HIGH, r35) is
  published only for x86_64, so the `linux/arm64` frontend image fails the HIGH-with-fix gate.
- Decision: publish **`linux/amd64` only** for `v0.1.0-portfolio` and `v0.2.0`, **without a vulnerability
  exception**. The amd64 images keep every gate (CRITICAL any, fixable HIGH, SBOM, scanned-archive checks).
- One switch: `PUBLISH_PLATFORMS` in `.github/workflows/images.yml` (`amd64`). The arm64 build, scan and
  publish jobs stay in the file; they run informationally (pull requests and manual runs, HIGH findings only
  warn, nothing depends on them) and gate again when the switch is `amd64 arm64`.
- `sha-<commit>` and `<version>` are always an image **index** whose entries are exactly the scanned
  per-architecture digests: one entry while only amd64 is published, two otherwise. (First real publish,
  2026-12-18: on GitHub's runner `buildx imagetools create` turns even one source into a one-entry OCI index,
  so a plain tag with the arch image's own digest cannot be produced. The workflow caught this through its
  post-create assertion and failed closed.) "Published is scanned" is therefore verified through the index
  entries: each must be the digest of the scanned, pushed `sha-<commit>-<arch>` image, with no extra entry and
  no empty digest; the version tag must have the same index digest as the commit tag.
- Local development is unaffected: Dockerfiles, Compose and `scripts/up.sh` still build natively on arm64
  Macs; no `--platform` is forced.
- **Restore criteria:** the Alpine aarch64 repository ships a busybox without the finding (re-check the
  version, then run the Images dry run on a pull request: arm64 shows no fixable HIGH), then set
  `PUBLISH_PLATFORMS: amd64 arm64`. Tracked as a ROADMAP follow-up.

## Amendment 2026-12-24: validated commits and matching SBOMs

- A commit is published only if the latest `ci.yml` and `security.yml` runs on `main` for exactly that commit
  succeeded, including `CI result`, `Security result` and `Gitleaks` (`scripts/release_gate.py`, `actions: read`).
  Until now this was a checklist step. The gate does not wait for a running workflow; the failed jobs are re-run.
- A release SBOM is attached only if it names the image ID of the published image (`scripts/verify_sbom.sh`).
  `v0.2.0`, a second tag on the commit of `v0.1.0-portfolio`, got the SBOMs of rebuilt images that the publish
  step had correctly discarded. Failing was chosen over regenerating the SBOM in the job that holds
  `contents: write`; such a tag now ends with a failed SBOM job and a manual step (RELEASE_CHECKLIST section 3).
- Published release images are rescanned weekly (`released-images.yml`).

## Reconsideration Conditions

- GitHub starts billing public Container registry storage or bandwidth, or the repository becomes private.
- The cloud cost evaluation (SHOP-088) selects an AWS container platform where Amazon ECR pull-through
  or replication is cheaper or required.
- Registry-enforced tag immutability or signed images (cosign, attestations) become a requirement.
