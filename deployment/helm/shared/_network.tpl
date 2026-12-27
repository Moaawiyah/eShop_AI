{{- /* Shared by both charts through symbolic links. Policies add up: a connection works only when one
       policy lets it out and another lets it in. */ -}}

{{- /* Everything in the namespace is closed in both directions. Each chart brings its own copy, so
       neither ever runs open without the other. */ -}}
{{- define "eshop.defaultDeny" -}}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ .Chart.Name }}-default-deny
  labels: {app.kubernetes.io/part-of: eshop}
  annotations: {argocd.argoproj.io/sync-options: "Prune=false,Delete=false"}  # stays even if it disappears from Git
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
{{- end }}

{{- /* One allowed connection between two components: `from`, `to`, `port`. */ -}}
{{- define "eshop.connection" -}}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ .from }}-to-{{ .to }}-out
  labels: {app.kubernetes.io/part-of: eshop}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/component: {{ .from }}}}
  policyTypes: [Egress]
  egress:
    - to: [{podSelector: {matchLabels: {app.kubernetes.io/component: {{ .to }}}}}]
      ports: [{port: {{ .port }}, protocol: TCP}]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ .from }}-to-{{ .to }}-in
  labels: {app.kubernetes.io/part-of: eshop}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/component: {{ .to }}}}
  policyTypes: [Ingress]
  ingress:
    - from: [{podSelector: {matchLabels: {app.kubernetes.io/component: {{ .from }}}}}]
      ports: [{port: {{ .port }}, protocol: TCP}]
{{- end }}

{{- /* One direction of a connection with the namespace `monitoring` (SHOP-089); the other half is in monitoring/.
       `side`: Ingress (from there to `component`) or Egress (from `component` to there); `peer`, `port`. */ -}}
{{- define "eshop.monitoring" -}}
{{- $in := eq .side "Ingress" -}}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ if $in }}{{ .peer }}-to-{{ .component }}-in{{ else }}{{ .component }}-to-{{ .peer }}-out{{ end }}
  labels: {app.kubernetes.io/part-of: eshop}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/component: {{ .component }}}}
  policyTypes: [{{ .side }}]
  {{ lower .side }}:
    - {{ if $in }}from{{ else }}to{{ end }}:
        - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
          podSelector: {matchLabels: {app.kubernetes.io/component: {{ .peer }}}}
      ports: [{port: {{ .port }}, protocol: TCP}]
{{- end }}
