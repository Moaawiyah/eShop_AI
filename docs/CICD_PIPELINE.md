# CI/CD Pipeline Diagram (SHOP-080)

Reusable diagram for the M7 report. Details: [DEVELOPMENT.md section 10.3](DEVELOPMENT.md),
[ARCHITECTURE.md section 10.6](ARCHITECTURE.md), [SECURITY.md sections 15.4 and 15.5](SECURITY.md) and
[ADR-0025](adr/0025-container-registry-and-image-publishing.md).

```mermaid
flowchart LR
  dev["Pull request<br/>(fork or branch)"] --> ci
  dev --> sec
  main["Push to main"] --> ci
  main --> sec
  tag["Version tag v*<br/>or manual run"] --> img

  subgraph ci["ci.yml (contents: read)"]
    chg["Detect changes<br/>(path filter, PR only)"] --> lint["Backend lint, types,<br/>import contracts"]
    chg --> shards["Backend tests<br/>4 shards + PostgreSQL + Redis"]
    shards --> cov["Backend coverage<br/>combine + 80% gate per<br/>critical module"]
    chg --> ai["AI evaluation suites"]
    chg --> fe["Frontend lint, types,<br/>tests, build, leak scan"]
    chg --> api["API types drift"]
    chg --> e2e["End-to-end<br/>5 jobs by project,<br/>buildx GHA cache"]
    repo["Repository<br/>docs, Compose, script tests, leak scan"]
    charts["Cluster manifests, 3 jobs<br/>Helm charts / Argo CD and<br/>admission / Monitoring"]
    lint & cov & ai & fe & api & e2e & repo & charts & chg --> cires{{"CI result<br/>(required, fails closed)"}}
  end

  subgraph sec["security.yml (contents: read)"]
    gl["Gitleaks<br/>(required)"]
    audit["pip-audit, npm audit,<br/>Trivy config, exceptions"]
    imgscan["Image scans<br/>Trivy + CycloneDX SBOM"]
    gl & audit & imgscan --> secres{{"Security result<br/>(required, fails closed)"}}
  end

  subgraph img["images.yml (publish only on tags and manual runs)"]
    plan["Plan: tag is semver, on main,<br/>CI and Security green<br/>for this commit?"] --> build["Build + Trivy scan + SBOM<br/>backend, frontend x amd64<br/>(arm64: information only,<br/>PUBLISH_PLATFORMS)<br/>(image-security.yml)"]
    build -->|"scanned image archive"| pubarch["Publish per architecture<br/>packages: write<br/>environment: release"]
    pubarch --> manifest["Multi-arch tags<br/>sha-commit, version<br/>(never overwritten)"]
    manifest --> sbom["SBOM names the published image?<br/>then attach to the release<br/>contents: write"]
  end

  cires & secres & gl --> merge(["Merge allowed<br/>(ruleset: CI result, Gitleaks, Security result)"])
  manifest --> ghcr[("ghcr.io/moaawiyah/<br/>eshop-ai-backend, eshop-ai-frontend")]
```

Reading guide

- Pull requests only build, test and scan; no job on a pull request holds a write token or a secret.
- `CI result` and `Security result` fail on any failure, cancellation or unexpected skip.
- The image that is published is the archive that was scanned (image ID checked), per architecture.
- Publishing needs a successful `CI result`, `Security result` and `Gitleaks` of the exact commit on `main`.
- Every test job ends with the log leakage scan (AC-036), which fails on a finding or on missing evidence.
- `Cluster manifests` always runs and needs no cluster: schemas, project rules and Trivy for the Helm charts, Argo CD and the
  monitoring, one job each. Every job also checks that broken manifests are refused (SHOP-086, SHOP-087, SHOP-089).
- `released-images.yml` rescans the published release images every week.
