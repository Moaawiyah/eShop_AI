{{- /* Shared by both charts (SHOP-086, ADR-0027) through symbolic links in their templates/ folders. */ -}}

{{- define "eshop.labels" -}}
{{ include "eshop.selector" . }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
app.kubernetes.io/part-of: eshop
{{- end }}

{{- /* Policies of both charts select pods by component, so a component name exists once per namespace. */ -}}
{{- define "eshop.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{- /* Pod level: no injected service variables (K1), no Kubernetes token, numeric user without root (K4). */ -}}
{{- define "eshop.podSecurity" -}}
enableServiceLinks: false
automountServiceAccountToken: false
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .uid }}
  runAsGroup: {{ .uid }}
  {{- if .fsGroup }}
  fsGroup: {{ .uid }}
  fsGroupChangePolicy: OnRootMismatch
  {{- end }}
  seccompProfile: {type: RuntimeDefault}
{{- end }}

{{- /* `component`, `resources`. A schema cannot compare two values, so the comparison is here. */ -}}
{{- define "eshop.resources" -}}
{{- $component := .component }}
{{- $resources := .resources }}
{{- range $kind := list "cpu" "memory" }}
  {{- $size := dict }}
  {{- range $side := list "requests" "limits" }}
    {{- $text := index $resources $side $kind }}
    {{- $number := regexFind "^[0-9]+" $text | int64 }}
    {{- if hasSuffix "Gi" $text }}{{ $number = mul $number 1024 }}{{ end }}
    {{- if and (eq $kind "cpu") (not (hasSuffix "m" $text)) }}{{ $number = mul $number 1000 }}{{ end }}
    {{- $_ := set $size $side $number }}
  {{- end }}
  {{- if gt $size.requests $size.limits }}{{ fail (printf "%s: %s request above its limit" $component $kind) }}{{ end }}
{{- end }}
{{- toYaml $resources }}
{{- end }}

{{- define "eshop.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: [ALL]}
{{- end }}
