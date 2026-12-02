from typing import Literal

from pydantic import Field

from insurance_shared.config import BaseServiceSettings
from policy_service import SERVICE_NAME


class PolicySettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/policy.db"

    quote_validity_days: int = Field(default=7, ge=1, le=30)
    max_start_delay_days: int = Field(default=30, ge=0, le=90)
    renewal_window_days: int = Field(default=30, ge=1, le=90)
    renewal_grace_days: int = Field(default=90, ge=0, le=365)

    # FR-POL-06: 0 disables the in-process sweep (use POST /internal/jobs/expire-policies from a scheduler instead).
    expiry_sweep_interval_seconds: float = Field(default=3600, ge=0)

    # POL-BR-25/26: where the policy wordings for the coverage-check RAG are read from.
    wording_source: Literal["local", "azure_blob"] = "local"
    wording_blob_container: str = "policy-wordings"
    wording_blob_prefix: str = ""
    wording_refresh_seconds: float = Field(default=300, ge=0)
    azure_storage_connection_string: str | None = None  # dev / Azurite; prefer the account URL + Entra ID in Azure
    azure_storage_account_url: str | None = None  # e.g. https://<account>.blob.core.windows.net

    consumer_queue: str = "policy-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
