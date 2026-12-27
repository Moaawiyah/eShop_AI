{{- /* Settings without secrets, written into the pod and not into a ConfigMap: old and new pods never share them.
       When an update fails, an old pod that restarts still gets the settings of its own version. This holds for
       Helm and for Argo CD. Input: a list of the texts below. */ -}}
{{- define "eshop.env" -}}
{{- range . }}{{- range $name, $value := fromYaml . }}
- {name: {{ $name }}, value: {{ $value | quote }}}
{{- end }}{{ end }}
{{- end }}

{{- /* The same for every process of the application. SCHEDULE_*: the worker runs these schedules, the API and the
       Watchdog check whether they ran, so different values would raise false alarms (ScheduleOverdue).
       METRICS_HOST: only Prometheus gets through to the metrics ports (network-policies.yaml). */ -}}
{{- define "eshop.sharedConfig" -}}
APP_ENV: {{ .Values.environment }}
APP_DEBUG: "false"
LOG_FORMAT: json
POSTGRES_HOST: {{ .Values.hosts.postgres | quote }}
POSTGRES_PORT: "5432"
POSTGRES_DB: eshop
POSTGRES_USER: eshop_app
REDIS_HOST: {{ .Values.hosts.redis | quote }}
REDIS_PORT: "6379"
REDIS_USER: eshop_app
METRICS_HOST: 0.0.0.0
SCHEDULE_SESSION_CLEANUP_ENABLED: "true"
SCHEDULE_SESSION_CLEANUP_INTERVAL_SECONDS: "3600"
SCHEDULE_GUEST_CART_CLEANUP_ENABLED: "true"
SCHEDULE_GUEST_CART_CLEANUP_INTERVAL_SECONDS: "86400"
SCHEDULE_IMPORT_FILE_CLEANUP_ENABLED: "true"
SCHEDULE_IMPORT_FILE_CLEANUP_INTERVAL_SECONDS: "3600"
SCHEDULE_PRICE_SYNC_ENABLED: "false"
SCHEDULE_PRICE_SYNC_INTERVAL_SECONDS: "3600"
# Would send prompts to a third party; the application refuses to start with it on.
LANGSMITH_TRACING: "false"
LANGCHAIN_TRACING_V2: "false"
{{- end }}

{{- define "eshop.appConfig" -}}
{{ include "eshop.sharedConfig" . }}
# Risk K8: at most 10 connections per process, and 1 more in the backend for its readiness check. While the
# backend is updated that is 22 for the backend, 10 for the worker, 2 for the Watchdog and 1 for a migration, of the
# 100 that PostgreSQL offers (limit of the project: 80).
DATABASE_POOL_SIZE: "5"
DATABASE_MAX_OVERFLOW: "5"
STORAGE_ADAPTER: local
STORAGE_LOCAL_ROOT: /var/media
SHUTDOWN_TIMEOUT_SECONDS: "20"
FEATURE_NOTIFICATIONS: {{ .Values.features.notifications | quote }}
{{- if .Values.features.notifications }}
MAIL_CATCHER_HOST: {{ .Values.hosts.mailpit | quote }}
MAIL_CATCHER_PORT: "1025"
{{- end }}
METRICS_ENABLED: "true"
METRICS_PORT: "9464"
WORKER_METRICS_PORT: "9465"
TRACING_ENABLED: {{ .Values.tracing.enabled | quote }}
{{- if .Values.tracing.enabled }}
TRACING_OTLP_ENDPOINT: http://otel-collector.monitoring.svc.cluster.local:4318
TRACING_SAMPLE_RATIO: {{ .Values.tracing.sampleRatio | quote }}
{{- end }}
{{- end }}

{{- /* Its own accounts: a read-only database role and a Redis user that reads the counters of the Gatekeeper. */ -}}
{{- define "eshop.watchdogConfig" -}}
WATCHDOG_POSTGRES_USER: eshop_watchdog
WATCHDOG_REDIS_USER: eshop_watchdog
WATCHDOG_API_URL: http://backend-metrics:9464  # `/ready` there; port 8000 is for the frontend only
WATCHDOG_PORT: "9466"
LLM_PROVIDER: mock
{{- end }}

{{- define "eshop.backendConfig" -}}
BACKEND_HOST: 0.0.0.0
BACKEND_PORT: "8000"
ALLOWED_ORIGINS: {{ .Values.publicOrigin | quote }}
APP_PUBLIC_URL: {{ .Values.publicOrigin | quote }}
SESSION_COOKIE_SECURE: {{ hasPrefix "https://" .Values.publicOrigin | quote }}
ADMIN_MFA_REQUIRED: "true"
FORWARDED_ALLOW_IPS: {{ .Values.network.podCidr | quote }}
FEATURE_AI_ASSISTANT: {{ .Values.features.assistant | quote }}
LLM_PROVIDER: mock
{{- end }}
