"""Typed application settings from environment variables (NFR-PORT-002).

Every value has a safe local default and is documented in the repository's
`.env.example`. A repository-root `.env` file is read when it exists; real
environment variables take precedence over it.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic_settings import NoDecode, SettingsConfigDict

from app.core.settings_catalog import REALWORLD, CatalogSettings, profile_store_problems
from app.core.settings_gatekeeper import GatekeeperSettings
from app.core.settings_images import ImageSettings
from app.core.settings_imports import ImportSettings
from app.core.settings_jobs import JobSettings
from app.core.settings_llm import REAL_PROVIDER, LlmSettings, real_provider_problems
from app.core.settings_logging import LogSettings
from app.core.settings_mcp import McpSettings
from app.core.settings_notifications import NotificationSettings
from app.core.settings_price_sync import PriceSyncSettings
from app.core.tracing_guard import assert_tracing_disabled

REPOSITORY_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
HOST_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+")
SHARED_ENVIRONMENTS = frozenset({"staging", "production"})
MIN_PSEUDONYM_KEY_LENGTH = 32
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

Environment = Literal["development", "test", "staging", "production"]


def _is_bare_origin(origin: str) -> bool:
    """True for `http(s)://host[:port]` without credentials, path, query or fragment."""
    try:
        parts = urlsplit(origin)
        _ = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return False
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and not parts.username
        and not parts.password
        and origin == f"{parts.scheme}://{parts.netloc}"
    )


class Settings(
    GatekeeperSettings,
    JobSettings,
    NotificationSettings,
    ImportSettings,
    PriceSyncSettings,
    ImageSettings,
    LlmSettings,
    McpSettings,
    LogSettings,
    CatalogSettings,
):
    """Backend configuration; invalid values stop start-up with a validation error."""

    model_config = SettingsConfigDict(
        env_file=REPOSITORY_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # the shared .env also holds frontend and later-milestone keys
        frozen=True,
        hide_input_in_errors=True,  # a rejected secret (AI_KEY_SALT, keys) is never echoed
    )

    app_env: Environment = "development"
    app_debug: bool = False
    backend_host: str = "127.0.0.1"
    backend_port: int = Field(default=8000, ge=1, le=65535)
    shutdown_timeout_seconds: int = Field(default=20, ge=1, le=120)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"
    # Browser origins allowed by CORS and the Origin check (NFR-SEC-009, SHOP-019).
    allowed_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    # Hosts whose https URLs may be referenced as product images (SHOP-042). Default empty:
    # only `/demo/...` asset paths. The server never fetches these URLs.
    catalog_image_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Feature flags (FR-PLAT-013, ADR-0009): read from FEATURE_<NAME>, off by default.
    feature_ai_assistant: bool = False
    feature_ai_assistant_streaming: bool = False  # SSE replies (SHOP-071); POST always works
    feature_external_product_sources: bool = False
    feature_external_llm: bool = False  # real LLM providers only (ADR-0020); not a product flag
    feature_notifications: bool = False

    @field_validator("log_level", "log_format", mode="before")
    @classmethod
    def _normalize_case(cls, value: object, info: ValidationInfo) -> object:
        if not isinstance(value, str):
            return value
        return value.strip().upper() if info.field_name == "log_level" else value.strip().lower()

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        """Accept a comma-separated string; strip blanks and trailing slashes."""
        items = value.split(",") if isinstance(value, str) else value
        if not isinstance(items, list):
            return items
        return [item.strip().rstrip("/") for item in items if str(item).strip()]

    @field_validator("catalog_image_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: object) -> object:
        items = value.split(",") if isinstance(value, str) else value
        if not isinstance(items, list):
            return items
        return [str(item).strip().lower() for item in items if str(item).strip()]

    @field_validator("catalog_image_hosts")
    @classmethod
    def _plain_hosts(cls, value: list[str]) -> list[str]:
        for host in value:
            if not HOST_PATTERN.fullmatch(host) or host.replace(".", "").isdigit():
                raise ValueError("CATALOG_IMAGE_HOSTS entries must be DNS host names")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def _bare_origins(cls, value: list[str]) -> list[str]:
        for origin in value:
            if not _is_bare_origin(origin):
                raise ValueError(
                    "ALLOWED_ORIGINS entries must be bare origins (scheme://host[:port])"
                )
        return value

    @model_validator(mode="after")
    def _https_origins_in_shared_environments(self) -> Settings:
        if self.app_env in SHARED_ENVIRONMENTS and any(
            not origin.startswith("https://") for origin in self.allowed_origins
        ):
            raise ValueError("ALLOWED_ORIGINS must use https in staging and production")
        return self

    @model_validator(mode="after")
    def _loopback_http_is_local_only(self) -> Settings:
        if not self.integration_allow_loopback_http:
            return self
        if self.app_env in SHARED_ENVIRONMENTS:
            raise ValueError("INTEGRATION_ALLOW_LOOPBACK_HTTP must be false in staging/production")
        hosts = [*self.integration_allowed_hosts, *self.image_ingest_allowed_hosts]
        if any(host not in LOOPBACK_HOSTS for host in hosts):
            raise ValueError("INTEGRATION_ALLOW_LOOPBACK_HTTP allows only loopback allowed hosts")
        return self

    @model_validator(mode="after")
    def _catalog_profile_matches_its_stores(self) -> Settings:
        """FR-IMP-025: the synthetic and the realworld catalog never share a store. The realworld
        catalog holds third-party material without a redistribution review, so it is local only."""
        if self.catalog_profile == REALWORLD and self.app_env in SHARED_ENVIRONMENTS:
            raise ValueError("CATALOG_PROFILE=realworld is local only (ADR-0029)")
        problems = profile_store_problems(
            profile=self.catalog_profile,
            postgres_db=self.postgres_db,
            redis_db=self.redis_db,
            storage_adapter=self.storage_adapter,
            storage_root=self.storage_local_root,
        )
        if problems:
            raise ValueError(f"CATALOG_PROFILE={self.catalog_profile}: " + "; ".join(problems))
        return self

    @model_validator(mode="after")
    def _real_llm_provider_needs_every_switch(self) -> Settings:
        """NFR-AI-017, ADR-0020: refuse to start with a half-enabled paid provider."""
        policy = self.gatekeeper_providers.get(REAL_PROVIDER)
        missing = real_provider_problems(
            provider=self.llm_provider,
            external_llm_enabled=self.feature_external_llm,
            api_key=self.llm_api_key,
            listed_providers=self.integration_enabled_providers,
            policy_enabled=policy is not None and policy.enabled,
            real_tokens_per_day=self.ai_real_provider_tokens_per_day,
            real_cents_per_day=self.ai_real_provider_cents_per_day,
            price_input_cents=self.llm_price_input_cents_per_mtok,
            price_output_cents=self.llm_price_output_cents_per_mtok,
            privacy_strict=self.ai_privacy_strict,
        )
        if missing:
            raise ValueError("LLM_PROVIDER=anthropic requires: " + "; ".join(missing))
        return self

    @model_validator(mode="after")
    def _key_salt_where_assistant_runs(self) -> Settings:
        """SHOP-082: the HMAC secret behind every assistant identity key must be configured
        wherever the assistant is on (outside tests) and in every shared environment, where
        a per-process key would give each worker its own counters."""
        if self.ai_key_salt.get_secret_value():
            return self
        needed = self.app_env in SHARED_ENVIRONMENTS or (
            self.feature_ai_assistant and self.app_env != "test"
        )
        if needed:
            raise ValueError(
                "AI_KEY_SALT must be set (at least 32 random bytes) when the assistant is on "
                "outside tests and in staging and production; generate one with "
                'python3 -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return self

    @model_validator(mode="after")
    def _tracing_stays_disabled(self) -> Settings:
        """ADR-0020: API, worker and MCP server all load Settings, so none starts with tracing."""
        assert_tracing_disabled()
        return self

    @model_validator(mode="after")
    def _output_cap_fits_the_request_budget(self) -> Settings:
        if self.ai_max_output_tokens > self.ai_tokens_per_request:
            raise ValueError("AI_MAX_OUTPUT_TOKENS must not exceed AI_TOKENS_PER_REQUEST")
        return self

    @model_validator(mode="after")
    def _stream_outlives_one_provider_call(self) -> Settings:
        if self.ai_stream_max_seconds < self.ai_request_timeout_seconds:
            raise ValueError("AI_STREAM_MAX_SECONDS must not be below AI_REQUEST_TIMEOUT_SECONDS")
        return self

    @model_validator(mode="after")
    def _email_needs_sealing_key(self) -> Settings:
        if self.feature_notifications and self.email_enabled and not self.notification_keys:
            raise ValueError("MAIL_CATCHER_HOST with FEATURE_NOTIFICATIONS needs a key")
        return self

    @model_validator(mode="after")
    def _no_debug_in_shared_environments(self) -> Settings:
        if self.app_debug and self.app_env in SHARED_ENVIRONMENTS:
            raise ValueError("APP_DEBUG must be false in staging and production")
        return self

    @model_validator(mode="after")
    def _secure_cookies_in_shared_environments(self) -> Settings:
        if self.app_env in SHARED_ENVIRONMENTS and not self.session_cookie_secure:
            raise ValueError("SESSION_COOKIE_SECURE must be true in staging and production")
        return self

    @model_validator(mode="after")
    def _store_passwords_in_shared_environments(self) -> Settings:
        if self.app_env not in SHARED_ENVIRONMENTS:
            return self
        if not self.postgres_password.get_secret_value():
            raise ValueError("POSTGRES_PASSWORD must be set in staging and production")
        if not self.redis_password.get_secret_value():
            raise ValueError("REDIS_PASSWORD must be set in staging and production")
        return self

    @model_validator(mode="after")
    def _staff_mfa_and_pseudonym_key_in_shared_environments(self) -> Settings:
        """SHOP-082 M-2 and L-3: names only the variables, never their values."""
        if self.app_env not in SHARED_ENVIRONMENTS:
            return self
        if not self.admin_mfa_required:
            raise ValueError("ADMIN_MFA_REQUIRED must be true in staging and production")
        if not self.mfa_keys:
            raise ValueError("MFA_ENCRYPTION_KEY must be set in staging and production")
        if len(self.log_pseudonym_key.get_secret_value()) < MIN_PSEUDONYM_KEY_LENGTH:
            raise ValueError(
                "LOG_PSEUDONYM_KEY must be set (at least 32 characters) in staging and production"
            )
        return self

    @property
    def api_docs_enabled(self) -> bool:
        """Interactive API documentation is served only locally (ARCHITECTURE section 4)."""
        return self.app_env in ("development", "test")


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, loaded once."""
    return Settings()
