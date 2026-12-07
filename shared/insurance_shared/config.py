"""Environment-driven settings (12-factor, AR-08)."""

import os
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEV_JWT_SECRET = "dev-only-insecure-jwt-secret-change-me-0123456789"  # noqa: S105 - well-known dev default, refused in production


class BaseServiceSettings(BaseModel):
    """Settings common to every service. Field ``foo_bar`` is read from env var ``FOO_BAR``."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    env: Literal["development", "test", "staging", "production"] = "development"
    service_name: str = "service"
    log_level: str = "INFO"
    database_url: str = "sqlite:///./data/service.db"

    jwt_secret: str = DEV_JWT_SECRET
    jwt_issuer: str = "insurance-platform"
    jwt_audience: str = "insurance-api"
    jwt_expires_minutes: int = Field(default=30, ge=1, le=60)

    messaging_backend: Literal["memory", "rabbitmq"] = "memory"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/%2F"
    events_exchange: str = "insurance.events"
    outbox_relay_interval_seconds: float = Field(default=2.0, gt=0)

    # SEC-15 HTTP security guardrails
    rate_limit_enabled: bool = True
    rate_limit_per_minute: int = Field(default=300, ge=1)
    auth_rate_limit_per_minute: int = Field(default=20, ge=1)
    ai_rate_limit_per_minute: int = Field(default=20, ge=1)
    max_request_bytes: int = Field(default=1_048_576, ge=1024)

    @classmethod
    def from_env(cls, **overrides: Any) -> Self:
        values: dict[str, Any] = {}
        for name in cls.model_fields:
            raw = os.environ.get(name.upper())
            if raw is not None and raw != "":
                values[name] = raw
        values.update(overrides)
        return cls(**values)

    @model_validator(mode="after")
    def _enforce_secret_strength(self) -> Self:
        """SEC-01: secret >= 32 bytes; the dev default is refused in production."""
        if len(self.jwt_secret.encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        if self.env == "production" and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError("JWT_SECRET must be set explicitly in production")
        if self.env == "production" and not self.rate_limit_enabled:
            raise ValueError("RATE_LIMIT_ENABLED=false is not allowed in production (SEC-15)")
        return self
