#!/usr/bin/env bash
# Local Kubernetes cluster of the eShop_AI project (SHOP-085, ADR-0027). Local only, no cloud account.
#
#   scripts/cluster.sh COMMAND [OPTIONS]     (commands: see usage below)
#
# Safe to repeat: `up` changes nothing when the cluster already matches. Every command works on this one
# cluster through its own kubeconfig (.cluster/<name>/kubeconfig); ~/.kube is never read or written.
# `down` deletes only a cluster that this script created from this folder. Guide: docs/DEVELOPMENT.md 7.4.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
K8S="$ROOT/deployment/kubernetes"
# shellcheck source=../deployment/kubernetes/versions.env
source "$K8S/versions.env"
NAME="${ESHOP_CLUSTER_NAME:-eshop}"
PORT="${ESHOP_CLUSTER_PORT:-30080}"
MARK=/etc/eshop-ai-cluster.yaml         # mount in the node that shows which folder created it (kind-cluster.yaml)
MIN_MEMORY_MIB=7600                     # Docker at 8 GB reports about 7,930 MiB

usage() {
  cat <<'EOF'
Usage: scripts/cluster.sh COMMAND [OPTIONS]

  tools [--install]   check kind, Helm and kubectl against versions.env; --install downloads kind and
                      Helm from their official releases into ~/.local/bin after a checksum check
  up                  create the cluster, or start and check the existing one
  images [COMMIT]     build, scan and load the images of a commit, by default the checked-out one, and the
                      pinned images of PostgreSQL, Redis, Mailpit and Argo CD (nothing is published)
  secrets [--rotate postgres|redis|keys|all]
                      create the network rules of the API server, the namespace, and the missing Secrets of the
                      application from random values; existing values are kept.
                      --rotate sets new ones for a group and restarts its users
  deploy [--revision BRANCH | --local REF]
                      everything from zero: up, images, secrets, Argo CD, and the application as Git describes it
  argocd COMMAND      install, promote, check, verify, sync, unblock, status, proofs, ui, uninstall (argocd --help, docs/GITOPS.md)
  monitoring COMMAND  up, status, ui, tracing on|off, proofs, down (monitoring --help, docs/MONITORING.md)
  status              node, pods, memory in use
  proofs [ARGS]       install the charts in throwaway namespaces and prove them (scripts/cluster_proofs);
                      --operations proves updates, rotations and recovery, --outages failing
                      migrations and database outages, --lifecycle the cluster itself
  rehearse COMMAND    failures, rollback, bad-releases, github-down: break things while customers order (rehearse --help, docs/GITOPS.md)
  down [--yes]        delete the cluster and its data (asks first)
  -h, --help          this text

Environment: ESHOP_CLUSTER_NAME (default eshop; must be eshop or eshop-<word>),
             ESHOP_CLUSTER_PORT (default 30080; the storefront on 127.0.0.1)
EOF
}
die() { echo "cluster.sh: $*" >&2; exit 1; }
say() { echo "==> $*"; }

[[ "$NAME" =~ ^eshop(-[a-z0-9]+)?$ ]] || die "cluster name '$NAME' refused (expected eshop or eshop-<word>)"
[[ "$PORT" =~ ^[1-9][0-9]{3,4}$ && "$PORT" -ge 1024 && "$PORT" -le 65535 ]] || die "port '$PORT' refused (1024 to 65535)"
NODE="$NAME-control-plane"
STATE="$ROOT/.cluster/$NAME"
export KUBECONFIG="$STATE/kubeconfig"
export KUBECACHEDIR="$STATE/kubectl-cache"  # kubectl would otherwise write to ~/.kube/cache
export PATH="$HOME/.local/bin:$PATH"    # where `tools --install` puts kind and Helm

kube() { kubectl --context "kind-$NAME" "$@"; }
sha256() { if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1; }
render() { sed -e "s|@NODE_IMAGE@|$NODE_IMAGE|" -e "s|@HOST_PORT@|$PORT|" -e "s|@STATE@|$STATE|" "$K8S/kind-cluster.yaml"; }
exists() { [[ -n "$(docker ps -aq --filter "label=io.x-k8s.kind.cluster=$NAME")" ]]; }
require_own() { # also works while the node is stopped or half created: the mount is part of the container
  local owner
  owner="$(docker inspect --format '{{range .HostConfig.Binds}}{{println .}}{{end}}' "$NODE" 2>/dev/null | sed -n "s|:$MARK.*||p")"
  owner="${owner#/host_mnt}"  # Docker Desktop puts this in front of every path of the Mac
  [[ -n "$owner" ]] || die "cluster '$NAME' was not created by this script. Nothing changed."
  [[ "$owner" = "$STATE/kind-cluster.yaml" ]] || die "cluster '$NAME' belongs to another folder (${owner%/.cluster/*}). Nothing changed. Use it from there, or set ESHOP_CLUSTER_NAME and ESHOP_CLUSTER_PORT for a second one."
}
need_docker() {
  command -v docker >/dev/null || die "Docker is required"
  docker info >/dev/null 2>&1 || die "the Docker daemon is not running"
}
need_cluster() { need_docker; exists || die "no cluster '$NAME': run scripts/cluster.sh up"; require_own; write_kubeconfig; }
write_kubeconfig() { # in one step: another command may be reading the file
  mkdir -p "$STATE"
  (umask 077; kind get kubeconfig --name "$NAME" >"$KUBECONFIG.$$") || { rm -f "$KUBECONFIG.$$"; die "kind does not give the access data of cluster '$NAME'"; }
  mv -f "$KUBECONFIG.$$" "$KUBECONFIG"
}

# --- tools ---------------------------------------------------------------------------------------------
platform() { echo "$(uname -s | tr '[:upper:]' '[:lower:]')_$(uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')"; }
pinned() { local key="$1_SHA256_$(platform)"; echo "${!key:-}"; }

fetch() { # url, expected sha256, target file
  [[ -n "$2" ]] || die "no pinned checksum for $(platform): nothing installed"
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
  (( minor >= want - 1 && minor <= want + 1 )) || die "kubectl $found does not support Kubernetes $KUBERNETES_VERSION (one minor version apart at most); update Docker Desktop or install a matching kubectl"
  say "kind $KIND_VERSION, Helm $HELM_VERSION, kubectl $found (cluster $KUBERNETES_VERSION)"
}

# --- up and down ---------------------------------------------------------------------------------------
up() {
  local memory
  need_docker; check_tools
  memory=$(( $(docker info --format '{{.MemTotal}}') / 1048576 ))
  (( memory >= MIN_MEMORY_MIB )) || die "Docker has $memory MiB; the cluster is planned for 8 GB (Docker Desktop, Settings, Resources)"
  if exists; then
    require_own
    [[ -f "$STATE/ready" ]] || die "the creation of cluster '$NAME' was interrupted. Nothing changed; recreate it with: scripts/cluster.sh down, then up"
    [[ "$(render)" = "$(cat "$STATE/kind-cluster.yaml")" ]] || die "cluster '$NAME' was created from another definition. Nothing changed; recreate it with: scripts/cluster.sh down, then up"
    if [[ "$(docker inspect --format '{{.State.Running}}' "$NODE")" != true ]]; then
      say "Starting the stopped cluster '$NAME'"; docker start "$NODE" >/dev/null
    fi
    write_kubeconfig; wait_ready
    say "Cluster '$NAME' already matches the definition (nothing changed)"
  else
    if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then die "port $PORT on 127.0.0.1 is in use; set ESHOP_CLUSTER_PORT"; fi
    mkdir -p "$STATE"; rm -f "$STATE/ready"; render >"$STATE/kind-cluster.yaml"
    say "Creating cluster '$NAME' (one node, Kubernetes $KUBERNETES_VERSION)"
    kind create cluster --name "$NAME" --config "$STATE/kind-cluster.yaml" --kubeconfig "$KUBECONFIG" --wait 180s --quiet
    chmod 600 "$KUBECONFIG"
    wait_ready
    touch "$STATE/ready"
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
  require_own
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
  local tar="$STATE/load.tar" arch found
  arch="$(docker version --format '{{.Server.Arch}}')"
  docker save --platform "linux/$arch" -o "$tar" "$1"
  # Not while `argocd unblock` ends a sync because an image is missing.
  PYTHONPATH="$ROOT/scripts" python3 -m cluster_proofs.lock "$STATE" kind load image-archive "$tar" --name "$NAME"
  rm -f "$tar"
  found="$(docker exec "$NODE" crictl inspecti -o json "$1")"
  [[ "$found" =~ \"architecture\":\ *\"$arch\" ]] || die "$1 is not a linux/$arch image in the node"
}

scan() { # image reference, output directory; always with the pinned scanner and both gates on
  rm -rf "$2"; mkdir -p "$2"
  docker save --platform "linux/$(docker version --format '{{.Server.Arch}}')" -o "$2/image.tar" "$1"
  local code=0
  env -u TRIVY_IMAGE HIGH_GATE=enforce "$ROOT/scripts/trivy_scan.sh" image "$2/image.tar" "$2" >"$2/scan.log" 2>&1 || code=$?
  rm -f "$2/image.tar"
  return "$code"
}
read_scan() { PYTHONPATH="$ROOT/scripts" python3 -m cluster_proofs.scan "$@"; }

upstream() { # pinned images of others, scanned and loaded under an `eshop-local/` name
  local ref out counts arch
  arch="$(docker version --format '{{.Server.Arch}}')"
  for ref in "$@"; do
    docker image inspect "$ref" >/dev/null 2>&1 || docker pull --quiet --platform "linux/$arch" "$ref" >/dev/null
    docker tag "$ref" "eshop-local/${ref%@*}"
    out="$STATE/scan-$(basename "${ref%%:*}")"
    # The project's gate doesn't cover them, so this only reports.
    scan "eshop-local/${ref%@*}" "$out" || true
    counts="$(read_scan "$out" 2>/dev/null)" || die "the scan of ${ref%@*} did not finish, so it is not loaded: $out/scan.log"
    say "Upstream image ${ref%@*}: $counts findings (critical: all, high: with a fix; reported, not a gate)"
    load "eshop-local/${ref%@*}"
    echo "$ref" >"$STATE/loaded-$(basename "${ref%%:*}")"  # with the digest, which the node does not know
  done
}
missing() { # those of the given images that this cluster does not have in this version
  local ref
  for ref in "$@"; do
    if [[ "$(cat "$STATE/loaded-$(basename "${ref%%:*}")" 2>/dev/null)" != "$ref" ]] \
      || ! docker exec "$NODE" crictl inspecti -q "eshop-local/${ref%@*}" >/dev/null 2>&1; then echo "$ref"; fi
  done
}

images() {
  local tag arch component ref out source="$ROOT"
  need_cluster
  trap 'rm -f "$STATE"/load.tar "$STATE"/scan-*/image.tar' EXIT
  if [[ -n "${1:-}" ]]; then  # another commit: from Git, so the files of this checkout play no part
    [[ "$1" =~ ^[0-9a-f]{7,40}$ ]] || die "'$1' is not a commit"
    tag="$(git -C "$ROOT" rev-parse --verify --quiet --short=12 "$1^{commit}")" || die "commit $1 is unknown here: git fetch"
    source="$STATE/source"
    rm -rf "$source"; mkdir -p "$source"
    # The images keep these modes: with the caller's 077 their users could not read a file.
    (umask 022; git -C "$ROOT" archive "$tag" backend frontend | tar -x -C "$source")
  else
    [[ -z "$(git -C "$ROOT" status --porcelain -- backend frontend)" ]] || die "backend/ or frontend/ has uncommitted changes; the image tag is the commit, so commit first"
    tag="$(git -C "$ROOT" rev-parse --short=12 HEAD)"
  fi
  arch="$(docker version --format '{{.Server.Arch}}')"
  # All images get an `eshop-local/` name: no tag of the Compose stacks or of a release is ever replaced.
  for component in backend frontend; do
    ref="eshop-local/$component:$tag" out="$STATE/scan-$component"
    say "Building $ref (linux/$arch)"
    docker buildx build --quiet --platform "linux/$arch" --provenance=false --sbom=false --load -t "$ref" "$source/$component" >/dev/null
    docker run --rm --network=none --memory=64m --entrypoint=sh "$ref" -c 'test -z "$(find /app ! -perm -004 | head -n 1)"' \
      || die "the user of $ref cannot read every file of /app, so it is not loaded: umask of the checkout?"
    scan "$ref" "$out" || die "the scan of $ref has findings or did not finish, so it is not loaded: $out/scan.log"
    echo "    scan passed"
    load "$ref"
  done
  upstream "$POSTGRES_IMAGE" "$REDIS_IMAGE" "$MAILPIT_IMAGE" "$ARGOCD_IMAGE"
  if [[ "$source" != "$ROOT" ]]; then rm -rf "$source"; fi
  echo "$tag" >"$STATE/image-tag"
  say "Loaded: $tag"
}

secrets() {
  need_cluster
  gitops admission  # the rules of the API server come before the namespace, so nothing can slip in
  say "Secrets of the application (values are never shown)"
  python3 "$ROOT/scripts/cluster_secrets.py" --context "kind-$NAME" "$@"
}

load_missing() {
  local ref
  trap 'rm -f "$STATE"/load.tar "$STATE"/scan-*/image.tar' EXIT
  for ref in $(missing "$@"); do upstream "$ref"; done
}
load_monitoring() { load_missing "$PROMETHEUS_IMAGE" "$ALERTMANAGER_IMAGE" "$KUBE_STATE_METRICS_IMAGE" "$GRAFANA_IMAGE"; }

monitoring() {
  case "${1:-} ${2:-}" in
    "up "|proofs*) load_monitoring ;;
    "tracing on") load_missing "$OTEL_COLLECTOR_IMAGE" "$JAEGER_IMAGE" ;;
  esac
  PYTHONPATH="$ROOT/scripts" python3 -m monitoring --cluster "$NAME" --port "$PORT" --state "$STATE" "$@"
}

gitops() { PYTHONPATH="$ROOT/scripts" python3 -m gitops --cluster "$NAME" --port "$PORT" --state "$STATE" "$@"; }

deploy() { # the tag comes first: a wrong option or an unknown branch stops before anything is created
  local tag
  tag="$(gitops tag "$@")"
  up; images "$tag"; secrets; gitops install "$@"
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
  images) [[ $# -le 1 ]] || die "unknown option: $2"; images "$@" ;;
  secrets) secrets "$@" ;;
  deploy) deploy "$@" ;;
  argocd) case "${1:-}" in ""|-h|--help) gitops --help ;; *) need_cluster; check_tools; gitops "$@" ;; esac ;;
  monitoring) case "${1:-}" in ""|-h|--help) monitoring --help ;; *) need_cluster; check_tools; monitoring "$@" ;; esac ;;
  status) status ;;
  proofs) need_cluster; check_tools
          PYTHONPATH="$ROOT/scripts" exec python3 -m cluster_proofs --cluster "$NAME" --port "$PORT" --state "$STATE" "$@" ;;
  rehearse) case "${1:-}" in ""|-h|--help) set -- --help ;; *) need_cluster; check_tools ;; esac
            [[ "$1" != failures ]] || (load_monitoring)  # it installs its own; the brackets: its trap must run before `exec`
            # `exec`: a signal for this script has to reach the program, which then puts everything back.
            PYTHONPATH="$ROOT/scripts" exec python3 -m rehearsals --cluster "$NAME" --port "$PORT" --state "$STATE" "$@" ;;
  down) [[ $# -eq 0 || ( $# -eq 1 && "$1" = --yes ) ]] || die "unknown option: $1"; down "${1:-}" ;;
  -h|--help) usage ;;
  *) usage >&2; die "unknown command: ${COMMAND:-(none)}" ;;
esac
