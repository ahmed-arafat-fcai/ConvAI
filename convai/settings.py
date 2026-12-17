"""Typed, validated application settings.

Loads the repository ``.env`` through python-dotenv once and exposes a cached
``Settings`` object. Tests disable dotenv at collection time, so the real local
``.env`` is never read during automated tests. Secrets are excluded from repr
and from ``safe_summary``.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env")

Environment = Literal["development", "test", "staging", "production"]
PLACEHOLDER_MARKERS = (
    "replace_with",
    "change_me",
    "change-me",
    "changeme",
    "not_configured",
    "placeholder",
    "your_",
)


def _is_placeholder(value: str) -> bool:
    normalized = value.strip().lower()
    return not normalized or any(marker in normalized for marker in PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    """Single source of truth for runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=None,
        case_sensitive=False,
        extra="ignore",
        populate_by_name=True,
    )

    # --- Runtime ---------------------------------------------------------
    environment: Environment = Field(
        default="development",
        validation_alias=AliasChoices("CONVAI_ENVIRONMENT", "ENVIRONMENT", "environment"),
    )
    app_name: str = Field(
        default="ConvAI",
        validation_alias=AliasChoices("CONVAI_APP_NAME", "app_name"),
    )
    log_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices("CONVAI_LOG_LEVEL", "LOG_LEVEL", "log_level"),
    )
    log_json: bool = Field(
        default=True,
        validation_alias=AliasChoices("CONVAI_LOG_JSON", "LOG_JSON", "log_json"),
    )

    # --- LLM -------------------------------------------------------------
    google_api_key: str = Field(
        default="", repr=False, validation_alias=AliasChoices("GOOGLE_API_KEY", "google_api_key")
    )
    llm_provider: str = Field(
        default="google",
        validation_alias=AliasChoices("CONVAI_LLM_PROVIDER", "LLM_PROVIDER", "llm_provider"),
    )
    llm_fallback_provider: str = Field(
        default="",
        validation_alias=AliasChoices(
            "CONVAI_LLM_FALLBACK_PROVIDER", "LLM_FALLBACK_PROVIDER", "llm_fallback_provider"
        ),
    )
    llm_model: str = Field(
        default="gemini-3.6-flash",
        validation_alias=AliasChoices("LLM_MODEL", "llm_model"),
    )
    llm_fallback_model: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_FALLBACK_MODEL", "llm_fallback_model"),
    )
    llm_temperature: float = Field(
        default=0.6,
        ge=0.0,
        le=2.0,
        validation_alias=AliasChoices("LLM_TEMPERATURE", "llm_temperature"),
    )
    llm_analytics_model: str = Field(
        default="gemini-3.6-flash",
        validation_alias=AliasChoices("GEMINI_ANALYTICS_MODEL", "llm_analytics_model"),
    )
    llm_timeout_seconds: float = Field(
        default=25.0,
        gt=0,
        le=300,
        validation_alias=AliasChoices("LLM_TIMEOUT_SECONDS", "llm_timeout_seconds"),
    )
    llm_max_retries: int = Field(
        default=2,
        ge=0,
        le=5,
        validation_alias=AliasChoices("LLM_MAX_RETRIES", "llm_max_retries"),
    )
    llm_retry_base_delay_seconds: float = Field(
        default=0.25,
        ge=0,
        le=10,
        validation_alias=AliasChoices("LLM_RETRY_BASE_DELAY_SECONDS", "llm_retry_base_delay_seconds"),
    )
    llm_circuit_failure_threshold: int = Field(
        default=3,
        ge=1,
        le=20,
        validation_alias=AliasChoices(
            "LLM_CIRCUIT_FAILURE_THRESHOLD", "llm_circuit_failure_threshold"
        ),
    )
    llm_circuit_cooldown_seconds: float = Field(
        default=30.0,
        ge=0,
        validation_alias=AliasChoices(
            "LLM_CIRCUIT_COOLDOWN_SECONDS", "llm_circuit_cooldown_seconds"
        ),
    )
    llm_input_cost_per_million: float = Field(
        default=0.0,
        ge=0,
        validation_alias=AliasChoices("LLM_INPUT_COST_PER_MILLION", "llm_input_cost_per_million"),
    )
    llm_output_cost_per_million: float = Field(
        default=0.0,
        ge=0,
        validation_alias=AliasChoices("LLM_OUTPUT_COST_PER_MILLION", "llm_output_cost_per_million"),
    )

    # --- PostgreSQL ------------------------------------------------------
    postgres_db_url: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("POSTGRES_DB_URL", "postgres_db_url"),
    )
    db_pool_min_size: int = Field(
        default=1, ge=0, le=50, validation_alias=AliasChoices("DB_POOL_MIN_SIZE", "db_pool_min_size")
    )
    db_pool_max_size: int = Field(
        default=10, ge=1, le=100, validation_alias=AliasChoices("DB_POOL_MAX_SIZE", "db_pool_max_size")
    )
    db_statement_timeout_ms: int = Field(
        default=10_000,
        ge=100,
        validation_alias=AliasChoices("DB_STATEMENT_TIMEOUT_MS", "db_statement_timeout_ms"),
    )

    # --- Telegram --------------------------------------------------------
    telegram_bot_token: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_BOT_TOKEN", "telegram_bot_token"),
    )
    telegram_admin_bot_token: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_ADMIN_BOT_TOKEN", "telegram_admin_bot_token"),
    )
    telegram_admin_chat_id: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_ADMIN_CHAT_ID", "telegram_admin_chat_id"),
    )
    telegram_admin_chat_ids: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_ADMIN_CHAT_IDS", "telegram_admin_chat_ids"),
    )
    telegram_admin_user_ids: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_ADMIN_USER_IDS", "telegram_admin_user_ids"),
    )
    telegram_webhook_secret: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("TELEGRAM_WEBHOOK_SECRET", "telegram_webhook_secret"),
    )
    telegram_api_base: str = Field(
        default="https://api.telegram.org",
        validation_alias=AliasChoices("TELEGRAM_API_BASE", "telegram_api_base"),
    )

    # --- Sales / knowledge ----------------------------------------------
    escrow_payment_number: str = Field(
        default="PAYMENT_NUMBER_NOT_CONFIGURED",
        validation_alias=AliasChoices("ESCROW_PAYMENT_NUMBER", "escrow_payment_number"),
    )
    sop_path: str = Field(
        default="",
        validation_alias=AliasChoices("CONVAI_SOP_PATH", "SOP_PATH", "sop_path"),
    )
    sop_write_path: str = Field(
        default="",
        validation_alias=AliasChoices("CONVAI_SOP_WRITE_PATH", "SOP_WRITE_PATH", "sop_write_path"),
    )
    knowledge_base_path: str = Field(
        default="",
        validation_alias=AliasChoices("CONVAI_KNOWLEDGE_BASE_PATH", "knowledge_base_path"),
    )

    # --- Authentication / security --------------------------------------
    session_secret: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("CONVAI_SESSION_SECRET", "SESSION_SECRET", "session_secret"),
    )
    session_ttl_seconds: int = Field(
        default=28_800,
        ge=60,
        le=604_800,
        validation_alias=AliasChoices("CONVAI_SESSION_TTL_SECONDS", "session_ttl_seconds"),
    )
    cookie_secure: bool = Field(
        default=False,
        validation_alias=AliasChoices("CONVAI_COOKIE_SECURE", "cookie_secure"),
    )
    admin_username: str = Field(
        default="admin",
        validation_alias=AliasChoices("CONVAI_ADMIN_USERNAME", "admin_username"),
    )
    admin_password_hash: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("CONVAI_ADMIN_PASSWORD_HASH", "admin_password_hash"),
    )
    admin_password: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("CONVAI_ADMIN_PASSWORD", "admin_password"),
    )
    ui_auth_required: bool = Field(
        default=True,
        validation_alias=AliasChoices("CONVAI_UI_AUTH_REQUIRED", "ui_auth_required"),
    )
    api_cors_origins: str = Field(
        default="",
        validation_alias=AliasChoices("CONVAI_API_CORS_ORIGINS", "api_cors_origins"),
    )
    rate_limit_per_minute: int = Field(
        default=120,
        ge=1,
        validation_alias=AliasChoices("RATE_LIMIT_PER_MINUTE", "rate_limit_per_minute"),
    )
    webhook_rate_limit_per_minute: int = Field(
        default=120,
        ge=1,
        validation_alias=AliasChoices(
            "WEBHOOK_RATE_LIMIT_PER_MINUTE", "webhook_rate_limit_per_minute"
        ),
    )
    login_rate_limit_per_minute: int = Field(
        default=10,
        ge=1,
        validation_alias=AliasChoices("LOGIN_RATE_LIMIT_PER_MINUTE", "login_rate_limit_per_minute"),
    )
    max_request_body_bytes: int = Field(
        default=1_000_000,
        ge=1_024,
        validation_alias=AliasChoices("MAX_REQUEST_BODY_BYTES", "max_request_body_bytes"),
    )
    max_upload_bytes: int = Field(
        default=10_000_000,
        ge=1_024,
        validation_alias=AliasChoices("MAX_UPLOAD_BYTES", "max_upload_bytes"),
    )

    # --- Email -----------------------------------------------------------
    smtp_server: str = Field(
        default="smtp.gmail.com",
        validation_alias=AliasChoices("SMTP_SERVER", "smtp_server"),
    )
    smtp_port: int = Field(
        default=587, ge=1, le=65_535, validation_alias=AliasChoices("SMTP_PORT", "smtp_port")
    )
    smtp_user: str = Field(
        default="", validation_alias=AliasChoices("SMTP_USER", "smtp_user")
    )
    smtp_password: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("SMTP_PASSWORD", "smtp_password"),
    )
    executive_email_recipient: str = Field(
        default="",
        validation_alias=AliasChoices("EXECUTIVE_EMAIL_RECIPIENT", "executive_email_recipient"),
    )

    # --- Workers ---------------------------------------------------------
    campaign_worker_interval_seconds: int = Field(
        default=30,
        ge=1,
        validation_alias=AliasChoices(
            "CAMPAIGN_WORKER_INTERVAL_SECONDS", "campaign_worker_interval_seconds"
        ),
    )
    campaign_claim_batch_size: int = Field(
        default=5,
        ge=1,
        le=100,
        validation_alias=AliasChoices("CAMPAIGN_CLAIM_BATCH_SIZE", "campaign_claim_batch_size"),
    )
    campaign_message_delay_seconds: float = Field(
        default=0.1,
        ge=0,
        validation_alias=AliasChoices(
            "CAMPAIGN_MESSAGE_DELAY_SECONDS", "campaign_message_delay_seconds"
        ),
    )
    campaign_max_attempts: int = Field(
        default=3,
        ge=1,
        le=10,
        validation_alias=AliasChoices("CAMPAIGN_MAX_ATTEMPTS", "campaign_max_attempts"),
    )

    @field_validator("environment", mode="before")
    @classmethod
    def _normalize_environment(cls, value: Any) -> Any:
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"dev", "local"}:
                return "development"
            if normalized in {"prod"}:
                return "production"
            if normalized in {"testing"}:
                return "test"
            return normalized
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: Any) -> Any:
        if isinstance(value, str):
            level = value.strip().upper()
            if level in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
                return level
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> Settings:
        if self.db_pool_min_size > self.db_pool_max_size:
            raise ValueError("DB_POOL_MIN_SIZE cannot exceed DB_POOL_MAX_SIZE")
        if self.environment == "production":
            if not self.cookie_secure:
                # Secure cookies are required in production; fail closed.
                raise ValueError("CONVAI_COOKIE_SECURE must be true in production")
            if _is_placeholder(self.session_secret) or len(self.session_secret) < 32:
                raise ValueError(
                    "CONVAI_SESSION_SECRET must be a non-placeholder value of at least 32 characters in production"
                )
        return self

    # --- Derived properties / helpers -----------------------------------
    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def admin_chat_allowlist(self) -> set[str]:
        values = [
            self.telegram_admin_chat_ids,
            self.telegram_admin_chat_id,
        ]
        result: set[str] = set()
        for raw in values:
            for part in raw.split(","):
                cleaned = part.strip()
                if cleaned and not _is_placeholder(cleaned):
                    result.add(cleaned)
        return result

    @property
    def admin_user_allowlist(self) -> set[str]:
        result: set[str] = set()
        for part in self.telegram_admin_user_ids.split(","):
            cleaned = part.strip()
            if cleaned and not _is_placeholder(cleaned):
                result.add(cleaned)
        return result

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.api_cors_origins.split(",") if item.strip()]

    @property
    def session_secret_value(self) -> str:
        """Return the signing secret or a deterministic dev-only fallback.

        Production is rejected at validation/startup when the secret is unset.
        """
        if self.session_secret:
            return self.session_secret
        if self.environment == "production":  # pragma: no cover - guarded earlier
            raise ValueError("Session secret is required in production")
        return "convai-development-session-secret-not-for-production"

    @property
    def resolved_sop_path(self) -> Path:
        if self.sop_path:
            return Path(self.sop_path).expanduser()
        local_private = PROJECT_DIR / "academy_sop.txt"
        if local_private.exists():
            return local_private
        return PROJECT_DIR / "knowledge_base" / "sop.md"

    def configuration_issues(self, *, role: str = "all") -> list[str]:
        """List production configuration problems without revealing values."""
        issues: list[str] = []
        if _is_placeholder(self.postgres_db_url):
            issues.append("POSTGRES_DB_URL is missing or a placeholder")
        if self.environment == "production":
            if _is_placeholder(self.telegram_webhook_secret):
                issues.append("TELEGRAM_WEBHOOK_SECRET is required in production")
            if _is_placeholder(self.session_secret) or len(self.session_secret) < 32:
                issues.append("CONVAI_SESSION_SECRET must be at least 32 non-placeholder characters")
            if not self.cookie_secure:
                issues.append("CONVAI_COOKIE_SECURE must be true in production")
            if _is_placeholder(self.admin_password_hash) and _is_placeholder(self.admin_password):
                issues.append("Admin password/hash is not configured")
            if self.admin_password_hash and _is_placeholder(self.admin_password_hash):
                issues.append("CONVAI_ADMIN_PASSWORD_HASH is a placeholder")
            if self.admin_password_hash and not self.admin_password_hash.startswith(("$2a$", "$2b$", "$2y$")):
                issues.append("CONVAI_ADMIN_PASSWORD_HASH is not a bcrypt hash")
            if _is_placeholder(self.google_api_key) and _is_placeholder(self.llm_provider):
                issues.append("No LLM provider credentials configured")
            if role in {"worker", "admin-bot", "all"} and not self.admin_chat_allowlist:
                issues.append("TELEGRAM_ADMIN_CHAT_ID(S) allow-list is not configured")
            if role in {"worker", "all"} and (
                _is_placeholder(self.telegram_bot_token) or _is_placeholder(self.escrow_payment_number)
            ):
                issues.append("Telegram bot token or escrow payment number is not configured")
        return issues

    def validate_startup(self, *, role: str = "all") -> None:
        issues = self.configuration_issues(role=role)
        if self.environment == "production" and issues:
            from convai.errors import ConfigurationError

            raise ConfigurationError(
                "Production configuration is incomplete: " + "; ".join(issues)
            )

    def safe_summary(self) -> dict[str, Any]:
        """Non-sensitive configuration summary suitable for logs/diagnostics."""
        return {
            "environment": self.environment,
            "log_level": self.log_level,
            "postgres_configured": not _is_placeholder(self.postgres_db_url),
            "google_api_key_configured": not _is_placeholder(self.google_api_key),
            "telegram_bot_configured": not _is_placeholder(self.telegram_bot_token),
            "admin_bot_configured": not _is_placeholder(self.telegram_admin_bot_token),
            "webhook_secret_configured": not _is_placeholder(self.telegram_webhook_secret),
            "session_secret_configured": bool(self.session_secret) and not _is_placeholder(
                self.session_secret
            ),
            "admin_password_hash_configured": bool(self.admin_password_hash),
            "admin_password_fallback_configured": bool(self.admin_password),
            "admin_chat_allowlist_count": len(self.admin_chat_allowlist),
            "ui_auth_required": self.ui_auth_required,
            "sop_path_configured": bool(self.sop_path),
            "smtp_configured": bool(self.smtp_user and self.smtp_password),
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (cached)."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear cached settings (used by tests and CLI diagnostics)."""
    get_settings.cache_clear()


def validate_environment_for_startup(role: str = "all") -> Settings:
    settings = get_settings()
    settings.validate_startup(role=role)
    return settings


__all__ = [
    "PROJECT_DIR",
    "Environment",
    "Settings",
    "clear_settings_cache",
    "get_settings",
    "validate_environment_for_startup",
]
