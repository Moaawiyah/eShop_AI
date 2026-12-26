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

{{- define "eshop.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: {drop: [ALL]}
{{- end }}
