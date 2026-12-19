#!/usr/bin/env bash
# Local Kubernetes cluster of the eShop_AI project (SHOP-085, ADR-0027). Local only, no cloud account.
#
#   scripts/cluster.sh COMMAND [OPTIONS]     (commands: see usage below)
#
# Safe to repeat: `up` changes nothing when the cluster already matches. Every command works on this one
# cluster through its own kubeconfig (.cluster/<name>/kubeconfig); ~/.kube/config is never read or written.
# `down` deletes only a cluster this script created. Guide: docs/DEVELOPMENT.md section 7.4.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
K8S="$ROOT/deployment/kubernetes"
# shellcheck source=../deployment/kubernetes/versions.env
source "$K8S/versions.env"
NAME="${ESHOP_CLUSTER_NAME:-eshop}"
PORT="${ESHOP_CLUSTER_PORT:-30080}"
MARK=/etc/eshop-ai-cluster              # file in the node: created by this script, from this definition (hash)
MIN_MEMORY_MIB=7600                     # Docker at 8 GB reports about 7,930 MiB
# The one known finding in the ARM64 frontend image (no fix in Alpine yet, SECURITY section 15). It may run
# locally; scripts/publish_images.sh and CI still refuse to publish it.
LOCAL_ONLY_FINDING="CVE-2026-124747"

usage() {
  cat <<'EOF'
Usage: scripts/cluster.sh COMMAND [OPTIONS]

  tools [--install]   check kind, Helm and kubectl against versions.env; --install downloads kind and
                      Helm from their official releases into ~/.local/bin after a checksum check
  up                  create the cluster, or start and check the existing one
  images              build, scan and load the images of the checked-out commit (nothing is published)
  status              node, pods, memory in use
  proofs [ARGS]       run the Batch A proofs in throwaway namespaces (scripts/cluster_proofs)
  down [--yes]        delete the cluster and its data (asks first)
  -h, --help          this text

Environment: ESHOP_CLUSTER_NAME (default eshop; must be eshop or eshop-<word>),
             ESHOP_CLUSTER_PORT (default 30080; the storefront on 127.0.0.1)
EOF
}
die() { echo "cluster.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }

[[ "$NAME" =~ ^eshop(-[a-z0-9]+)?$ ]] || die "cluster name '$NAME' refused (expected eshop or eshop-<word>)"
[[ "$PORT" =~ ^[0-9]{4,5}$ && "$PORT" -ge 1024 && "$PORT" -le 65535 ]] || die "port '$PORT' refused (1024 to 65535)"
NODE="$NAME-control-plane"
STATE="$ROOT/.cluster/$NAME"
NOT_OURS="cluster '$NAME' was not created by this script, or its creation was interrupted. If it is yours: kind delete cluster --name $NAME."
export KUBECONFIG="$STATE/kubeconfig"

kube() { kubectl --context "kind-$NAME" "$@"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
render() { sed -e "s|@NODE_IMAGE@|$NODE_IMAGE|" -e "s|@HOST_PORT@|$PORT|" "$K8S/kind-cluster.yaml"; }
exists() { docker ps -aq --filter "label=io.x-k8s.kind.cluster=$NAME" | grep -q .; }
mark() { docker cp "$NODE:$MARK" - 2>/dev/null | tar -xO 2>/dev/null || true; }  # works on a stopped node too
need_docker() {
  command -v docker >/dev/null || die "Docker is required"
  docker info >/dev/null 2>&1 || die "the Docker daemon is not running"
}
need_cluster() { need_docker; exists || die "no cluster '$NAME': run scripts/cluster.sh up"; write_kubeconfig; }
write_kubeconfig() { mkdir -p "$STATE"; (umask 077; kind get kubeconfig --name "$NAME" >"$KUBECONFIG"); }

# --- tools ---------------------------------------------------------------------------------------------
platform() { echo "$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')"; }
pinned() { local key="$1_SHA256_$(platform)"; echo "${!key:?no pinned checksum for $(platform)}"; }

fetch() { # url, expected sha256, target file
  curl -fsSL --proto '=https' --proto-redir '=https' -o "$3" "$1" || die "download failed: $1"
  [[ "$(sha256 "$3")" = "$2" ]] || die "checksum mismatch for $1: nothing installed"
}

install_tools() {
  local dir="$HOME/.local/bin" tmp slug
  slug="$(platform | tr _ -)"
  tmp="$(mktemp -d)"
  # shellcheck disable=SC2064 -- expand now: `tmp` is local
  trap "rm -rf '$tmp'" EXIT
  mkdir -p "$dir"
  fetch "https://github.com/kubernetes-sigs/kind/releases/download/$KIND_VERSION/kind-$slug" "$(pinned KIND)" "$tmp/kind"
  fetch "https://get.helm.sh/helm-$HELM_VERSION-$slug.tar.gz" "$(pinned HELM)" "$tmp/helm.tar.gz"
  tar -xzf "$tmp/helm.tar.gz" -C "$tmp" "$slug/helm"
  install -m 755 "$tmp/kind" "$dir/kind"
  install -m 755 "$tmp/$slug/helm" "$dir/helm"
  say "Installed kind $KIND_VERSION and Helm $HELM_VERSION in $dir (checksums verified)"
}

check_tools() {
  local tool found minor want
  for tool in kind helm kubectl; do command -v "$tool" >/dev/null || die "$tool is missing: scripts/cluster.sh tools --install (kubectl comes with Docker Desktop)"; done
  found="$(kind version | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
  [[ "$found" = "$KIND_VERSION" ]] || die "kind $found found, $KIND_VERSION is pinned"
  found="$(helm version --template '{{.Version}}')"
  [[ "$found" = "$HELM_VERSION" ]] || die "Helm $found found, $HELM_VERSION is pinned"
  found="$(kubectl version --client -o json | grep -oE '"gitVersion": *"v[0-9.]+' | grep -oE 'v[0-9.]+')"
  minor="$(echo "$found" | cut -d. -f2)" want="$(echo "$KUBERNETES_VERSION" | cut -d. -f2)"
  (( minor >= want - 1 && minor <= want + 1 )) || die "kubectl $found does not support Kubernetes $KUBERNETES_VERSION (one minor version apart at most)"
  say "kind $KIND_VERSION, Helm $HELM_VERSION, kubectl $found (cluster $KUBERNETES_VERSION)"
}

# --- up and down ---------------------------------------------------------------------------------------
up() {
  local wanted actual memory
  need_docker; check_tools
  memory=$(( $(docker info --format '{{.MemTotal}}') / 1048576 ))
  (( memory >= MIN_MEMORY_MIB )) || die "Docker has $memory MiB; the cluster is planned for 8 GB (Docker Desktop, Settings, Resources)"
  wanted="$(render | if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | cut -d' ' -f1)"
  if exists; then
    actual="$(mark)"
    [[ -n "$actual" ]] || die "$NOT_OURS Nothing changed."
    [[ "$actual" = "$wanted" ]] || die "cluster '$NAME' was created from another definition. Nothing changed; recreate it with: scripts/cluster.sh down, then up"
    if [[ "$(docker inspect --format '{{.State.Running}}' "$NODE")" != true ]]; then
      say "Starting the stopped cluster '$NAME'"; docker start "$NODE" >/dev/null
    fi
    write_kubeconfig; wait_ready
    say "Cluster '$NAME' already matches the definition (nothing changed)"
  else
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then die "port $PORT on 127.0.0.1 is in use; set ESHOP_CLUSTER_PORT"; fi
    mkdir -p "$STATE"; render >"$STATE/kind-cluster.yaml"
    say "Creating cluster '$NAME' (one node, Kubernetes $KUBERNETES_VERSION)"
    kind create cluster --name "$NAME" --config "$STATE/kind-cluster.yaml" --kubeconfig "$KUBECONFIG" --wait 180s --quiet
    chmod 600 "$KUBECONFIG"
    wait_ready
    docker exec "$NODE" sh -c "printf %s '$wanted' >$MARK"
  fi
  say "Ready. Storefront port once an application is installed: http://127.0.0.1:$PORT"
  echo "    kubectl: export KUBECONFIG=$KUBECONFIG"
}

wait_ready() {
  local tries=0
  until kube get --raw /readyz >/dev/null 2>&1; do
    (( ++tries <= 60 )) || die "the Kubernetes API did not become ready within 2 minutes"; sleep 2
  done
  kube wait --for=condition=Ready "node/$NODE" --timeout=180s >/dev/null
  kube -n kube-system rollout status deployment/coredns daemonset/kindnet daemonset/kube-proxy --timeout=180s >/dev/null
  kube -n local-path-storage rollout status deployment/local-path-provisioner --timeout=180s >/dev/null
}

down() {
  local answer
  need_docker
  if ! exists; then say "No cluster '$NAME': nothing to delete"; return 0; fi
  [[ -n "$(mark)" ]] || die "$NOT_OURS Nothing deleted."
  if [[ "${1:-}" != --yes ]]; then
    [[ -t 0 ]] || die "down deletes cluster '$NAME' and its data; pass --yes to confirm non-interactively"
    read -r -p "Delete cluster '$NAME' and all data in it? Type the cluster name to confirm: " answer
    [[ "$answer" = "$NAME" ]] || die "not confirmed; nothing deleted"
  fi
  # kind deletes by its own cluster label; nothing else in Docker carries it.
  kind delete cluster --name "$NAME" --kubeconfig "$KUBECONFIG" --quiet
  rm -rf "${STATE:?}"
  # The shared `kind` network goes only when no kind cluster is left; Docker refuses while it is in use.
  if [[ -z "$(kind get clusters --quiet 2>/dev/null)" ]]; then docker network rm kind >/dev/null 2>&1 || true; fi
  say "Cluster '$NAME' deleted. Images on this computer are kept."
}

# --- images --------------------------------------------------------------------------------------------
load() { # image reference on this computer
  local tar="$STATE/load.tar" arch
  arch="$(docker version --format '{{.Server.Arch}}')"
  docker save --platform "linux/$arch" -o "$tar" "$1"
  kind load image-archive "$tar" --name "$NAME"
  rm -f "$tar"
  docker exec "$NODE" crictl inspecti -o json "$1" | grep -qE "\"architecture\": *\"$arch\"" || die "$1 is not a linux/$arch image in the node"
}

unexpected_findings() { # scan directory: gate findings other than the one known local-only finding
  python3 - "$1" "$LOCAL_ONLY_FINDING" <<'PY'
import json, pathlib, sys
found = set()
for name in ("gate-critical.json", "gate-high.json"):
    for result in json.loads((pathlib.Path(sys.argv[1]) / name).read_text()).get("Results") or []:
        found |= {v["VulnerabilityID"] for v in result.get("Vulnerabilities") or []}
        found |= {"secret:" + s["RuleID"] for s in result.get("Secrets") or []}
print(" ".join(sorted(found - {sys.argv[2]})))
PY
}

images() {
  local tag arch component ref scan extra
  need_cluster
  [[ -z "$(git -C "$ROOT" status --porcelain -- backend frontend)" ]] || die "backend/ or frontend/ has uncommitted changes; the image tag is the commit, so commit first"
  tag="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
  arch="$(docker version --format '{{.Server.Arch}}')"
  for component in backend frontend; do
    ref="eshop-ai-$component:$tag" scan="$STATE/scan-$component"
    say "Building $ref (linux/$arch)"
    docker buildx build --quiet --platform "linux/$arch" --provenance=false --sbom=false --load -t "$ref" "$ROOT/$component" >/dev/null
    rm -rf "$scan"; mkdir -p "$scan"
    docker save --platform "linux/$arch" -o "$STATE/scan.tar" "$ref"
    if "$ROOT/scripts/trivy_scan.sh" image "$STATE/scan.tar" "$scan" >"$scan/scan.log" 2>&1; then
      echo "    scan passed"
    else
      [[ -s "$scan/gate-critical.json" && -s "$scan/gate-high.json" ]] || die "the scan of $ref did not finish: $scan/scan.log"
      extra="$(unexpected_findings "$scan")"
      [[ -z "$extra" ]] || die "the scan of $ref found more than the known $LOCAL_ONLY_FINDING: $extra (not loaded)"
      echo "    scan: only the known $LOCAL_ONLY_FINDING. This image may run here and must not be published."
    fi
    rm -f "$STATE/scan.tar"
    load "$ref"
  done
  for ref in "$POSTGRES_IMAGE" "$REDIS_IMAGE"; do
    # Own tag: the digest may be newer than the tag other local stacks use, which stays untouched.
    docker image inspect "$ref" >/dev/null 2>&1 || docker pull --quiet --platform "linux/$arch" "$ref" >/dev/null
    docker tag "$ref" "eshop-local/${ref%@*}"
    load "eshop-local/${ref%@*}"
  done
  echo "$tag" >"$STATE/image-tag"
  say "Loaded: $tag"
}

status() {
  need_cluster
  kube get nodes -o wide
  kube get pods -A
  docker stats --no-stream --format 'Node memory: {{.MemUsage}}' "$NODE"
}

COMMAND="${1:-}"; [[ $# -gt 0 ]] && shift
case "$COMMAND" in
  tools) case "${1:-}" in "") ;; --install) install_tools ;; *) die "unknown option: $1" ;; esac; check_tools ;;
  up) [[ $# -eq 0 ]] || die "unknown option: $1"; up ;;
  images) [[ $# -eq 0 ]] || die "unknown option: $1"; images ;;
  status) status ;;
  proofs) need_cluster; check_tools
          PYTHONPATH="$ROOT/scripts" exec python3 -m cluster_proofs --cluster "$NAME" --port "$PORT" --state "$STATE" "$@" ;;
  down) [[ $# -eq 0 || ( $# -eq 1 && "$1" = --yes ) ]] || die "unknown option: $1"; down "${1:-}" ;;
  -h|--help) usage ;;
  *) usage >&2; die "unknown command: ${COMMAND:-(none)}" ;;
esac
