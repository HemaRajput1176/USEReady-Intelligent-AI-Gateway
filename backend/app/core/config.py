"""Core application configuration loaded strictly from environment variables."""

from functools import lru_cache
import json
import os
from typing import Annotated

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized gateway settings validated via Pydantic."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "LLM Gateway"
    app_version: str = "0.1.0"
    environment: str = "development"
    phase: str = "Phase 1 Foundation"
    log_level: str = "INFO"
    debug: bool = False

    host: str = "0.0.0.0"
    port: int = 8000

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    trusted_hosts: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["*"])
    proxy_headers_enabled: bool = True
    forwarded_allow_ips: str = "127.0.0.1"

    # Infrastructure
    database_url: str | None = None
    database_sync_url: str | None = None
    redis_url: str | None = None
    redis_required: bool = False
    redis_max_connections: int = 20
    redis_socket_timeout_seconds: float = 2.0
    redis_socket_connect_timeout_seconds: float = 2.0
    check_dependencies_on_health: bool = False
    dependency_probe_timeout_seconds: float = 1.5

    # Distributed Rate Limiting
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = 60
    rate_limit_global_rpm: int = 120
    rate_limit_global_tpm: int = 120_000
    rate_limit_default_key_rpm: int = 30
    rate_limit_default_key_tpm: int = 30_000
    rate_limit_default_provider_rpm: int = 30
    rate_limit_default_provider_tpm: int = 30_000

    # Distributed Circuit Breaker & Retry Caps
    circuit_breaker_enabled: bool = True
    circuit_breaker_failure_threshold: int = 3
    circuit_breaker_recovery_timeout_seconds: int = 30
    circuit_breaker_half_open_max_probes: int = 1
    circuit_breaker_success_threshold: int = 1
    max_provider_attempts: int = 3

    # Zero-Paid-API & Budget Policy (Default: strictly zero paid spending)
    zero_paid_api_policy: bool = True
    allow_paid_providers: bool = False
    max_monthly_spend_usd: float = 0.0

    # Gateway & Admin Authentication Foundation
    require_auth: bool = False
    require_gateway_api_key: bool = False
    gateway_api_key_hashes: Annotated[list[str], NoDecode] = Field(default_factory=list)
    gateway_api_key_pepper: str = Field(default="", repr=False)
    require_admin_api_key: bool = False
    admin_api_key_hashes: Annotated[list[str], NoDecode] = Field(default_factory=list)
    max_request_body_bytes: int = 262_144
    expose_docs_in_production: bool = False
    provider_execution_timeout_seconds: float = 30.0

    # Commercial SaaS Identity, Session & Tenant BYOK Encryption Foundation (Phase 12)
    saas_registration_enabled: bool = True
    saas_session_secret: str = Field(default="", repr=False)
    saas_session_ttl_minutes: int = 720
    byok_encryption_key: str = Field(default="", repr=False)
    byok_encryption_key_id: str = "k1"
    byok_previous_encryption_keys: Annotated[dict[str, str], NoDecode] = Field(
        default_factory=dict, repr=False
    )

    # Transactional Email, Verification, Recovery & Onboarding (Phase 15)
    app_public_url: str = "http://127.0.0.1:3000"
    email_enabled: bool = False
    email_provider: str = "none"  # none | smtp | disabled
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = Field(default="", repr=False)
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    smtp_from_email: str = "noreply@useready.local"
    smtp_from_name: str = "USEReady AI Gateway"
    smtp_timeout_seconds: float = 10.0
    smtp_require_tls_cert: bool = True
    email_worker_enabled: bool = True
    email_worker_poll_interval_seconds: float = 2.0
    email_worker_batch_size: int = 10
    email_max_retries: int = 4
    email_base_backoff_seconds: int = 15
    email_max_queue_depth: int = 5000
    email_verification_ttl_minutes: int = 60
    password_reset_ttl_minutes: int = 30
    invitation_ttl_days: int = 7
    email_auth_rate_limit_rpm: int = 10

    # Commercial Billing, Metering & Sandbox Checkout (Phase 16 — strictly sandbox while zero-paid)
    billing_mode: str = "sandbox"  # sandbox only when ZERO_PAID_API_POLICY=true
    billing_live_payments_enabled: bool = False
    billing_webhook_secret: str = Field(default="", repr=False)
    billing_default_currency: str = "USD"
    billing_default_tax_rate_pct: str = "0.00"

    # Discovery Schedule & Manual Refresh Policy
    discovery_enabled: bool = False
    discovery_interval_minutes: int = 360
    discovery_timeout_seconds: float = 5.0

    # Local Provider Foundation: Ollama (never assumed installed or running)
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434"
    ollama_timeout_seconds: float = 5.0
    ollama_default_models: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Eligible Free-Tier Hosted Providers (optional; never committed or logged)
    groq_enabled: bool = False
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_api_key: str | None = Field(default=None, repr=False)
    groq_free_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-safeguard-20b",
        ]
    )
    groq_rpm_limit: int = 30
    groq_tpm_limit: int = 8000
    groq_daily_request_limit: int = 1000

    huggingface_enabled: bool = False
    huggingface_base_url: str = "https://router.huggingface.co"
    huggingface_api_token: str | None = Field(default=None, repr=False)

    # Google Gemini remains disabled unless explicitly consented & enabled
    gemini_enabled: bool = False
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_api_key: str | None = Field(default=None, repr=False)
    gemini_free_models: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "gemini-2.5-flash-lite",
            "gemini-2.5-flash",
            "gemini-3-flash-preview",
            "gemini-2.0-flash",
        ]
    )

    # Cross-Provider Fallback & Transient Retry Policy (free/local targets only)
    provider_transient_retries: int = 1
    fallback_enabled: bool = True
    default_fallback_model: str | None = "qwen2.5:0.5b"
    fallback_routes: Annotated[dict[str, list[str]], NoDecode] = Field(
        default_factory=lambda: {
            "openai/gpt-oss-120b": [
                "openai/gpt-oss-20b",
                "qwen/qwen3.8-27b",
                "qwen2.5:0.5b",
            ],
            "openai/gpt-oss-20b": ["qwen/qwen3.8-27b", "qwen2.5:0.5b"],
            "qwen/qwen3.8-27b": ["openai/gpt-oss-20b", "qwen2.5:0.5b"],
            "openai/gpt-oss-safeguard-20b": ["qwen2.5:0.5b"],
        }
    )

    @field_validator(
        "cors_origins",
        "trusted_hosts",
        "ollama_default_models",
        "groq_free_models",
        "gemini_free_models",
        "gateway_api_key_hashes",
        "admin_api_key_hashes",
        mode="before",
    )
    @classmethod
    def parse_comma_list(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("byok_previous_encryption_keys", mode="before")
    @classmethod
    def parse_previous_byok_keys(
        cls, value: str | dict[str, str]
    ) -> dict[str, str]:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return {}
            if raw.startswith("{"):
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("byok_previous_encryption_keys JSON must be an object.")
                return {str(k).strip(): str(v).strip() for k, v in parsed.items() if str(k).strip() and str(v).strip()}
            pairs: dict[str, str] = {}
            for chunk in raw.split(","):
                if "=" in chunk:
                    kid, ksec = chunk.split("=", 1)
                    if kid.strip() and ksec.strip():
                        pairs[kid.strip()] = ksec.strip()
            return pairs
        return value

    @field_validator("fallback_routes", mode="before")
    @classmethod
    def parse_fallback_routes(
        cls, value: str | dict[str, list[str]]
    ) -> dict[str, list[str]]:
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return {}
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("fallback_routes JSON must be an object mapping model -> list.")
            return {
                str(k): [str(item) for item in v]
                for k, v in parsed.items()
                if isinstance(v, list)
            }
        return value

    def get_provider_credential(
        self, provider_slug: str, env_var: str | None = None
    ) -> str | None:
        """Resolve credential safely from process env or Settings (.env), never logging it."""
        if env_var:
            env_val = os.getenv(env_var)
            if env_val:
                return env_val
        slug_map = {
            "groq": self.groq_api_key,
            "gemini": self.gemini_api_key,
            "huggingface": self.huggingface_api_token,
        }
        return slug_map.get(provider_slug)

    @property
    def effective_saas_session_secret(self) -> str:
        """Resolve session signing secret safely (never falls back silently in production)."""
        if self.saas_session_secret:
            return self.saas_session_secret
        if self.gateway_api_key_pepper:
            return f"saas-session:{self.gateway_api_key_pepper}"
        return "local-dev-only-saas-session-secret-do-not-use-in-prod"

    @property
    def effective_byok_encryption_key(self) -> str:
        """Resolve BYOK vault key safely (never falls back silently in production)."""
        if self.byok_encryption_key:
            return self.byok_encryption_key
        if self.gateway_api_key_pepper:
            return f"byok-vault:{self.gateway_api_key_pepper}"
        return "local-dev-only-byok-encryption-key-do-not-use-in-prod"

    @property
    def effective_billing_webhook_secret(self) -> str:
        """Resolve sandbox webhook HMAC secret safely."""
        if self.billing_webhook_secret:
            return self.billing_webhook_secret
        return f"billing-webhook:{self.effective_saas_session_secret}"

    @model_validator(mode="after")
    def apply_require_auth(self) -> "Settings":
        """When REQUIRE_AUTH=true, enforce both gateway and administrative authentication."""
        if self.require_auth:
            self.require_gateway_api_key = True
            self.require_admin_api_key = True
        return self

    def validate_production_security(self) -> None:
        """Enforce mandatory security controls when running in production."""
        if self.environment.strip().lower() != "production":
            return
        if self.debug:
            raise ValueError("DEBUG=true is forbidden in production.")
        if "require_auth" in self.model_fields_set and not self.require_auth:
            raise ValueError(
                "Production environment forbids disabling authentication via REQUIRE_AUTH=false."
            )
        if not self.require_gateway_api_key or not self.require_admin_api_key:
            raise ValueError(
                "Production environment requires REQUIRE_AUTH=true (or REQUIRE_GATEWAY_API_KEY=true and REQUIRE_ADMIN_API_KEY=true)."
            )
        if not self.gateway_api_key_hashes or not self.admin_api_key_hashes:
            raise ValueError(
                "Production environment requires configured GATEWAY_API_KEY_HASHES and ADMIN_API_KEY_HASHES."
            )
        if not self.byok_encryption_key and not self.gateway_api_key_pepper:
            raise ValueError(
                "Production environment requires explicit BYOK_ENCRYPTION_KEY (or configured pepper)."
            )
        hex_chars = frozenset("0123456789abcdefABCDEF")
        for label, digests in (
            ("GATEWAY_API_KEY_HASHES", self.gateway_api_key_hashes),
            ("ADMIN_API_KEY_HASHES", self.admin_api_key_hashes),
        ):
            for digest in digests:
                if len(digest) != 64 or not all(ch in hex_chars for ch in digest):
                    raise ValueError(
                        f"Production environment requires 64-char SHA-256 hex digests in {label} (never plaintext keys)."
                    )
        if not self.gateway_api_key_pepper or len(self.gateway_api_key_pepper) < 16:
            raise ValueError(
                "Production environment requires GATEWAY_API_KEY_PEPPER (>= 16 chars)."
            )
        if not self.cors_origins or "*" in self.cors_origins:
            raise ValueError(
                "Production environment requires explicit non-empty CORS_ORIGINS without wildcard '*'."
            )
        for origin in self.cors_origins:
            if not (origin.startswith("https://") or origin.startswith("http://")):
                raise ValueError(
                    "CORS_ORIGINS entries in production must use explicit http:// or https:// origins."
                )
        if self.email_enabled:
            if not self.app_public_url.startswith("https://"):
                raise ValueError(
                    "Production email delivery requires HTTPS APP_PUBLIC_URL."
                )
            if self.email_provider.strip().lower() == "smtp":
                if not self.smtp_host.strip():
                    raise ValueError("Production SMTP requires SMTP_HOST.")
                if not (self.smtp_use_tls or self.smtp_use_ssl):
                    raise ValueError("Production SMTP requires TLS or SSL enabled.")
                if not self.smtp_require_tls_cert:
                    raise ValueError(
                        "Production SMTP forbids disabling TLS certificate verification."
                    )
        if "trusted_hosts" in self.model_fields_set and (
            not self.trusted_hosts or "*" in self.trusted_hosts
        ):
            raise ValueError(
                "Production environment requires explicit TRUSTED_HOSTS without empty list or wildcard '*'."
            )
        if "saas_session_secret" in self.model_fields_set and len(self.saas_session_secret.strip()) < 16:
            raise ValueError(
                "Production SAAS_SESSION_SECRET must be at least 16 characters when explicitly set."
            )
        if (self.zero_paid_api_policy or not self.allow_paid_providers) and (
            self.billing_live_payments_enabled
            or self.billing_mode.strip().lower() != "sandbox"
        ):
            raise ValueError(
                "Live billing cannot be enabled while ZERO_PAID_API_POLICY=true or ALLOW_PAID_PROVIDERS=false."
            )


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
