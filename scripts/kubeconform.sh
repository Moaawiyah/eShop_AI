# shellcheck shell=bash
# Validation against the pinned Kubernetes version, shared by check_charts.sh, check_argocd.sh and check_monitoring.sh,
# which source this file after versions.env. kubeconform reads the schemas from GitHub; every schema is downloaded once per run.
#
#   conform FOLDER CACHE [SCHEMAS]    FOLDER: manifests   CACHE: folder for downloaded schemas, new in every run
#                                     SCHEMAS: folder with the schemas of further kinds (the definitions have none themselves)
#
# Repeated at most twice, and only when every error is a failed download: GitHub did not answer, or with 429 or 5xx.
# An invalid object, an unknown kind (also what a missing schema looks like) or any other message fails at once.

only_failed_downloads() { # report
  local errors downloads others
  errors="$(sed -nE 's/^Summary: .* Invalid: 0, Errors: ([1-9][0-9]*), Skipped: [0-9]+$/\1/p' <<<"$1")"
  downloads="$(grep -c ' failed validation: failed downloading schema at ' <<<"$1")"
  others="$(grep -cvE '^Summary: | failed validation: failed downloading schema at ' <<<"$1")"
  [[ -n "$errors" && "$errors" = "$downloads" && "$others" = 0 ]]
}

conform() {
  local report code try
  local base="https://raw.githubusercontent.com/yannh/kubernetes-json-schema/${KUBERNETES_SCHEMAS_COMMIT:?}"
  local mounts=(-v "$1:/manifests:ro" -v "$2:/cache")
  local options=(-strict -summary -cache /cache -kubernetes-version "${KUBERNETES_VERSION#v}"
    -schema-location "$base/{{.NormalizedKubernetesVersion}}-standalone{{.StrictSuffix}}/{{.ResourceKind}}{{.KindSuffix}}.json")
  if [[ -n "${3:-}" ]]; then
    mounts+=(-v "$3:/schemas:ro")
    options+=(-skip CustomResourceDefinition -schema-location '/schemas/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json')
  fi
  mkdir -p "$2" || return 1
  # Before the runs: the messages of a download by `docker run` would count as another error.
  docker image inspect "${KUBECONFORM_IMAGE:?}" >/dev/null 2>&1 || docker pull --quiet "$KUBECONFORM_IMAGE" >&2 || return 1
  for try in 1 2 3; do
    code=0
    report="$(docker run --rm --user "$(id -u):$(id -g)" "${mounts[@]}" "$KUBECONFORM_IMAGE" "${options[@]}" /manifests 2>&1)" || code=$?
    printf '%s\n' "$report"
    if [[ "$code" = 0 ]]; then return 0; fi
    if [[ "$try" = 3 ]] || ! only_failed_downloads "$report"; then return "$code"; fi
    echo "Only downloads of schemas failed (try $try of 3): again in 10 seconds"
    sleep 10
  done
}
