from typing import Self

from pydantic import Field, SecretStr, model_validator

from customer_service import SERVICE_NAME
from insurance_shared.config import BaseServiceSettings
from insurance_shared.security.passwords import PRODUCTION_MIN_ITERATIONS

# Dev-only default; refused in production by the validator below (SEC-14).
DEV_KYC_HASH_KEY = "dev-only-kyc-hash-key-change-me-0123456789"


class CustomerSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/customer.db"

    password_hash_iterations: int = Field(default=PRODUCTION_MIN_ITERATIONS, ge=1_000)
    login_max_failed_attempts: int = Field(default=5, ge=1, le=20)
    login_lockout_minutes: int = Field(default=15, ge=1, le=1440)

    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    kyc_hash_key: SecretStr = SecretStr(DEV_KYC_HASH_KEY)  # CUS-BR-23 / SEC-14

    @model_validator(mode="after")
    def _production_iterations(self) -> Self:
        """CUS-BR-19 / SEC-02."""
        if self.env == "production" and self.password_hash_iterations < PRODUCTION_MIN_ITERATIONS:
            raise ValueError(f"PASSWORD_HASH_ITERATIONS must be >= {PRODUCTION_MIN_ITERATIONS} in production")
        key = self.kyc_hash_key.get_secret_value()
        if len(key.encode()) < 32:
            raise ValueError("KYC_HASH_KEY must be at least 32 bytes")
        if self.env == "production" and key == DEV_KYC_HASH_KEY:
            raise ValueError("KYC_HASH_KEY must be set explicitly in production")
        return self
