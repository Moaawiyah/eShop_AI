"""The settings of every workload, by name: a new one is approved here (SHOP-086). Where a value decides about security, it is
fixed as well; None leaves the value to the picture of the charts (picture.py). Values of the local cluster."""

from __future__ import annotations

ORIGIN = "http://127.0.0.1:30080"
APPLICATION: dict[str, str | None] = {
    "APP_ENV": "development", "APP_DEBUG": "false", "LOG_FORMAT": None,
    "DATABASE_POOL_SIZE": None, "DATABASE_MAX_OVERFLOW": None,  # their sum: rules.connections
    "POSTGRES_HOST": "postgres", "POSTGRES_PORT": "5432", "POSTGRES_DB": "eshop", "POSTGRES_USER": "eshop_app",
    "REDIS_HOST": "redis", "REDIS_PORT": "6379", "REDIS_USER": "eshop_app",
    "STORAGE_ADAPTER": "local", "STORAGE_LOCAL_ROOT": None, "SHUTDOWN_TIMEOUT_SECONDS": None,
    "FEATURE_NOTIFICATIONS": None, "MAIL_CATCHER_HOST": "mailpit", "MAIL_CATCHER_PORT": "1025",  # the only mail server
    "LANGSMITH_TRACING": "false", "LANGCHAIN_TRACING_V2": "false",  # would send prompts to a third party
}  # fmt: skip
SETTINGS: dict[str, dict[str, str | None]] = {
    "postgres": {"POSTGRES_USER": "postgres", "POSTGRES_DB": None, "POSTGRES_APP_DB": "eshop", "POSTGRES_APP_USER": "eshop_app",
                 "POSTGRES_MIGRATION_USER": "eshop_migrator"},
    "redis": {"REDIS_USER": "eshop_app"},
    "mailpit": {"MP_SMTP_BIND_ADDR": None, "MP_UI_BIND_ADDR": None, "MP_MAX_MESSAGES": None},
    "worker": APPLICATION,
    "backend": APPLICATION | {
        "BACKEND_HOST": None, "BACKEND_PORT": None, "ALLOWED_ORIGINS": ORIGIN, "APP_PUBLIC_URL": ORIGIN,
        "SESSION_COOKIE_SECURE": "false",  # plain HTTP on 127.0.0.1; an https origin switches it on
        "ADMIN_MFA_REQUIRED": "true", "FORWARDED_ALLOW_IPS": "10.244.0.0/16",  # whose X-Forwarded-For is believed (risk K3)
        "FEATURE_AI_ASSISTANT": None, "LLM_PROVIDER": "mock",  # no network, no key, no cost
    },
    "migrate": {"APP_ENV": "development", "POSTGRES_HOST": "postgres", "POSTGRES_PORT": "5432", "POSTGRES_DB": "eshop",
                "POSTGRES_MIGRATION_USER": "eshop_migrator", "MIGRATION_ALLOW_NEWER_DATABASE": "true"},
    "frontend": {"BACKEND_INTERNAL_URL": "http://backend:8000", "TRUSTED_PROXY_ADDRESSES": ""},  # believes no address in a header
}  # fmt: skip


def setting_problems(name: str, found: dict[str, str]) -> list[str]:
    wanted = SETTINGS.get(name, {})
    problems = [f"{name}: {key} is not {value or 'empty'}" for key, value in wanted.items()
                if value is not None and key in found and found[key] != value]  # fmt: skip
    if found.keys() != wanted.keys():
        problems.append(f"{name}: settings differ from the approved ones ({', '.join(sorted(found.keys() ^ wanted.keys()))})")
    return problems
