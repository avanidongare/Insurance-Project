from decimal import Decimal
from typing import Literal

from pydantic import Field

from fraud_service import SERVICE_NAME
from insurance_shared.config import BaseServiceSettings


class FraudSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/fraud.db"

    # BR-04 / FRD-BR-03: must match claim-service's FRAUD_REVIEW_AMOUNT_THRESHOLD (same env var in deployment).
    fraud_review_amount_threshold: Decimal = Field(default=Decimal("100000.00"), gt=0)
    fraud_risk_score_threshold: int = Field(default=70, ge=1, le=100)

    ai_backend: Literal["rules", "llm", "claude"] = "rules"
    # FRD-BR-04: this agent's own backend (e.g. rules while the other agents use GPT-4o); None -> ai_backend.
    fraud_ai_backend: Literal["rules", "llm", "claude"] | None = None
    # skill.md AI-PROV-01: LLM service + model / deployment name (e.g. azure_openai + gpt-4o); claude = llm.
    ai_provider: Literal["anthropic", "foundry", "azure_openai"] = "anthropic"
    ai_model: str | None = None
    azure_openai_endpoint: str | None = None  # key: AZURE_OPENAI_API_KEY, else Microsoft Entra ID

    @property
    def effective_backend(self) -> str:
        return self.fraud_ai_backend or self.ai_backend

    consumer_queue: str = "fraud-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
