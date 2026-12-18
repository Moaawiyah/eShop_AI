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

## Reconsideration Conditions

- GitHub starts billing public Container registry storage or bandwidth, or the repository becomes private.
- The cloud cost evaluation (SHOP-088) selects an AWS container platform where Amazon ECR pull-through
  or replication is cheaper or required.
- Registry-enforced tag immutability or signed images (cosign, attestations) become a requirement.
