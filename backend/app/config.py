"""Application configuration loaded from environment variables.

Every external provider is optional. The application starts without any AI or
search credentials and reports the missing capabilities through
``GET /api/system/status``.
"""

from __future__ import annotations

import json
import logging
import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

AIProviderName = Literal["openai", "anthropic", "gemini"]
SearchProviderName = Literal["brave", "tavily", "serper"]


class Settings(BaseSettings):
    # The repository-root .env is read first, then backend/.env (later files win); real env vars win over both.
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    app_env: Literal["development", "production", "test"] = "development"
    app_name: str = "ResearchPilot AI"
    log_level: str = "INFO"

    database_url: str = "sqlite:///./researchpilot.db"
    db_pool_size: int = 5
    db_max_overflow: int = 5

    jwt_secret_key: SecretStr = SecretStr("")
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    password_reset_minutes: int = 60

    frontend_url: str = "http://localhost:5173"
    backend_url: str = "http://localhost:8000"
    cors_origins: str = ""
    cookie_secure: bool | None = None
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"

    # AI providers (all optional)
    ai_provider: str = ""  # openai | anthropic | gemini | empty = first configured
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-5-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-sonnet-5-5"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-2.5-flash"
    ai_timeout_seconds: float = 120.0
    ai_max_output_tokens: int = 4000
    ai_max_retries: int = 2
    # JSON: {"model-name": {"input_per_million": 0.25, "output_per_million": 2.0}}
    model_pricing_json: str = ""

    # Search providers (all optional)
    search_provider: str = ""  # brave | tavily | serper | empty = first configured
    brave_search_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    serper_api_key: SecretStr | None = None
    search_timeout_seconds: float = 20.0
    search_requests_per_second: float = 1.0
    search_max_retries: int = 2

    # Server-side page retrieval (accessibility checks)
    fetch_enabled: bool = True
    fetch_timeout_seconds: float = 10.0
    fetch_max_bytes: int = 2_000_000
    fetch_max_redirects: int = 3
    fetch_user_agent: str = "ResearchPilotBot/1.0 (+https://github.com/OlehDatsyk/researchpilot-ai)"

    # Usage limits
    max_runs_per_workspace_per_month: int = 100
    max_concurrent_runs_per_workspace: int = 2
    max_search_requests_per_run: int = 40
    max_ai_requests_per_run: int = 12
    max_tokens_per_run: int = 250_000
    max_run_seconds: int = 1200
    max_chat_messages_per_user_per_day: int = 200
    max_sources_per_project: int = 300

    # Background worker
    embedded_worker: bool = True
    worker_poll_seconds: float = 2.0
    worker_stale_seconds: int = 300
    max_run_attempts: int = 2

    # Email (password reset)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = ""
    smtp_starttls: bool = True

    # Rate limiting (in-process)
    auth_rate_limit_per_minute: int = 10
    api_rate_limit_per_minute: int = 300

    # Frontend serving
    serve_frontend: bool = True
    frontend_dist: str = Field(default="../frontend/dist")

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        # Render and Heroku-style URLs use postgres:// - SQLAlchemy needs a driver name.
        if value.startswith("postgres://"):
            value = "postgresql+psycopg://" + value[len("postgres://") :]
        elif value.startswith("postgresql://"):
            value = "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_production

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        if not origins and not self.is_production:
            origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
        return origins

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    def secret_value(self, name: str) -> str | None:
        value = getattr(self, name, None)
        if value is None:
            return None
        raw = value.get_secret_value() if isinstance(value, SecretStr) else str(value)
        return raw.strip() or None

    def model_pricing(self) -> dict[str, dict[str, float]]:
        if not self.model_pricing_json.strip():
            return {}
        try:
            data = json.loads(self.model_pricing_json)
        except json.JSONDecodeError:
            logger.warning("MODEL_PRICING_JSON is not valid JSON; cost estimates disabled")
            return {}
        result: dict[str, dict[str, float]] = {}
        if isinstance(data, dict):
            for model, prices in data.items():
                if isinstance(prices, dict):
                    try:
                        result[str(model)] = {
                            "input_per_million": float(prices["input_per_million"]),
                            "output_per_million": float(prices["output_per_million"]),
                        }
                    except (KeyError, TypeError, ValueError):
                        continue
        return result


_generated_dev_secret: str | None = None


def resolve_jwt_secret(settings: Settings) -> str:
    """Return the JWT secret, refusing weak secrets in production."""
    global _generated_dev_secret
    secret = settings.secret_value("jwt_secret_key")
    if secret and len(secret) >= 32:
        return secret
    if settings.is_production:
        raise RuntimeError("JWT_SECRET_KEY must be set to at least 32 characters in production")
    if secret:
        logger.warning("JWT_SECRET_KEY is shorter than 32 characters; acceptable only for local development")
        return secret
    if _generated_dev_secret is None:
        _generated_dev_secret = secrets.token_urlsafe(48)
        logger.warning(
            "JWT_SECRET_KEY not set - generated a temporary secret. Sessions end when the server restarts."
        )
    return _generated_dev_secret


@lru_cache
def get_settings() -> Settings:
    return Settings()
