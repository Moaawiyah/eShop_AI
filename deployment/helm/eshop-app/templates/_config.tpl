{{- define "eshop.appConfig" -}}
APP_ENV: {{ .Values.environment }}
APP_DEBUG: "false"
LOG_FORMAT: json
# Risk K8: at most 10 connections per process. While the backend is updated that is 20 for the backend, 10 for
# the worker and 1 for a migration, of the 100 that PostgreSQL offers (limit of the project: 80).
DATABASE_POOL_SIZE: "5"
DATABASE_MAX_OVERFLOW: "5"
POSTGRES_HOST: {{ .Values.hosts.postgres | quote }}
POSTGRES_PORT: "5432"
POSTGRES_DB: eshop
POSTGRES_USER: eshop_app
REDIS_HOST: {{ .Values.hosts.redis | quote }}
REDIS_PORT: "6379"
REDIS_USER: eshop_app
STORAGE_ADAPTER: local
STORAGE_LOCAL_ROOT: /var/media
SHUTDOWN_TIMEOUT_SECONDS: "20"
FEATURE_NOTIFICATIONS: {{ .Values.features.notifications | quote }}
{{- if .Values.features.notifications }}
MAIL_CATCHER_HOST: {{ .Values.hosts.mailpit | quote }}
MAIL_CATCHER_PORT: "1025"
{{- end }}
# Tracing would send prompts to a third party; the application refuses to start with it on.
LANGSMITH_TRACING: "false"
LANGCHAIN_TRACING_V2: "false"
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
