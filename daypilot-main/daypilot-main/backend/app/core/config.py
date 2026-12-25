"""Environment configuration for DayPilot backend."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: str = "INFO"

    # Supabase
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_service_role_key: str = ""

    # Auth verification
    supabase_jwks_url: str = ""
    supabase_jwt_secret: str = ""
    auth_verify_mode: Literal["auto", "jwks", "hs256", "remote"] = "auto"
    supabase_jwt_issuer: str = ""
    supabase_jwt_audience: str = "authenticated"
    auth_jwks_cache_seconds: int = Field(default=300, ge=30, le=3600)

    # CORS
    cors_allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # AI Extraction
    ai_provider: Literal["auto", "gemini", "rule_based"] = "auto"
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    ai_request_timeout_seconds: float = Field(default=15.0, ge=1.0, le=60.0)
    ai_rate_limit_per_minute: int = Field(default=20, ge=1, le=300)

    # Reminder Worker
    reminder_poll_seconds: float = Field(default=15.0, ge=1.0, le=300.0)
    reminder_max_attempts: int = Field(default=5, ge=1, le=20)
    reminder_lease_seconds: int = Field(default=60, ge=15, le=600)
    reminder_batch_size: int = Field(default=20, ge=1, le=200)

    # Optional P1 Telegram
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""

    @field_validator("supabase_url", "supabase_jwks_url", "supabase_jwt_issuer", mode="before")
    @classmethod
    def _strip_trailing_slash(cls, value: str | None) -> str:
        if value is None:
            return ""
        return str(value).strip().rstrip("/")

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [
            item.strip().rstrip("/")
            for item in self.cors_allowed_origins.split(",")
            if item.strip()
        ]
        # Never allow wildcard with credentials in production
        if self.app_env == "production":
            origins = [origin for origin in origins if origin != "*"]
        return origins

    @property
    def supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_publishable_key)

    @property
    def worker_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_service_role_key)

    @property
    def effective_jwks_url(self) -> str:
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url}/auth/v1/.well-known/jwks.json"
        return ""

    @property
    def effective_issuer(self) -> str:
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer
        if self.supabase_url:
            return f"{self.supabase_url}/auth/v1"
        return ""

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token.strip())

    def config_warnings(self) -> list[str]:
        warnings: list[str] = []
        if not self.supabase_configured:
            warnings.append("Supabase URL or publishable key is not configured.")
        if self.app_env == "production" and not self.cors_origins_list:
            warnings.append("CORS_ALLOWED_ORIGINS must list explicit origins in production.")
        if self.ai_provider == "gemini" and not self.gemini_api_key:
            warnings.append("AI_PROVIDER=gemini without GEMINI_API_KEY will fall back to rule_based parser.")
        return warnings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
