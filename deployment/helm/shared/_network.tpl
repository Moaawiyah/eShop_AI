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

{{- /* A connection with the namespace `monitoring` (SHOP-089); the other half is in monitoring/. Two templates, because nothing
       in the charts may decide about a direction. The first: from there (`peer`) to `component`, `port`. */ -}}
{{- define "eshop.fromMonitoring" -}}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ .peer }}-to-{{ .component }}-in
  labels: {app.kubernetes.io/part-of: eshop}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/component: {{ .component }}}}
  policyTypes: [Ingress]
  ingress:
    - from:
        - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
          podSelector: {matchLabels: {app.kubernetes.io/component: {{ .peer }}}}
      ports: [{port: {{ .port }}, protocol: TCP}]
{{- end }}

{{- /* From `component` to there. */ -}}
{{- define "eshop.toMonitoring" -}}
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: {{ .component }}-to-{{ .peer }}-out
  labels: {app.kubernetes.io/part-of: eshop}
spec:
  podSelector: {matchLabels: {app.kubernetes.io/component: {{ .component }}}}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
          podSelector: {matchLabels: {app.kubernetes.io/component: {{ .peer }}}}
      ports: [{port: {{ .port }}, protocol: TCP}]
{{- end }}
