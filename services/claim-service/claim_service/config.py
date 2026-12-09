from decimal import Decimal
from typing import Literal

from pydantic import Field

from claim_service import SERVICE_NAME
from insurance_shared.config import BaseServiceSettings


class ClaimSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/claim.db"

    policy_service_url: str = "http://localhost:8002"
    policy_service_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    # CLM-BR-31: customer status for the decision recommendation (no retry; failure = missing input).
    customer_service_url: str = "http://localhost:8001"
    customer_service_timeout_seconds: float = Field(default=3.0, gt=0, le=30)

    # BR-04: configurable per environment (same variable name as the Fraud Detection Agent).
    fraud_review_amount_threshold: Decimal = Field(default=Decimal("100000.00"), gt=0)

    ai_backend: Literal["rules", "llm", "claude", "off"] = "rules"  # claude = llm (skill.md AI-PROV-01)
    # skill.md AI-PROV-01: LLM service + model / deployment name for every agent (e.g. azure_openai + gpt-4o).
    ai_provider: Literal["anthropic", "foundry", "azure_openai"] = "anthropic"
    ai_model: str | None = None
    # CLM-BR-35: Claim Decision Agent backend; None -> follow ai_backend.
    decision_ai_backend: Literal["rules", "llm", "claude", "off"] | None = None

    # CLM-BR-43: Customer Support Agent backend; None -> follow ai_backend.
    support_ai_backend: Literal["rules", "llm", "claude", "off"] | None = None

    # FR-CLM-07 / CLM-BR-21..24: advisory RAG coverage check (retrieval in policy-service).
    coverage_check_enabled: bool = True
    coverage_top_k: int = Field(default=6, ge=1, le=12)
    coverage_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    # CLM-BR-26: the coverage check's generation backend, independent of the other agents.
    coverage_ai_backend: Literal["rules", "llm", "claude"] | None = None  # None -> follow ai_backend; claude = llm
    coverage_ai_model: str | None = None  # None -> ai_model (AI_MODEL) / insurance_ai.base.DEFAULT_MODEL
    coverage_ai_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    coverage_llm_timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    # CLM-BR-27: where Claude is served from. "foundry" = Claude in Microsoft Foundry (model = deployment name).
    coverage_ai_provider: Literal["anthropic", "foundry", "azure_openai"] | None = None  # None -> ai_provider
    anthropic_foundry_resource: str | None = None  # or ANTHROPIC_FOUNDRY_BASE_URL; key: ANTHROPIC_FOUNDRY_API_KEY
    anthropic_foundry_base_url: str | None = None  # (read by the SDK) - unset key -> Microsoft Entra ID
    coverage_ai_fallback_model: str | None = None  # Foundry: second deployment for client-side refusal fallback
    # CLM-BR-28: Azure OpenAI deployment (e.g. GPT-4o in Foundry). Key: AZURE_OPENAI_API_KEY, else Entra ID.
    azure_openai_endpoint: str | None = None  # https://<resource>.openai.azure.com/
    openai_api_version: str | None = None  # default insurance_ai.base.AZURE_OPENAI_API_VERSION

    @property
    def effective_coverage_backend(self) -> str:
        backend = self.coverage_ai_backend or self.ai_backend
        return "claude" if backend == "llm" else backend  # "claude" is the agent's LLM path, whatever the provider

    @property
    def effective_coverage_provider(self) -> str:
        return self.coverage_ai_provider or self.ai_provider

    @property
    def effective_coverage_model(self) -> str | None:
        return self.coverage_ai_model or self.ai_model

    @property
    def effective_decision_backend(self) -> str:
        backend = self.decision_ai_backend or self.ai_backend
        return "claude" if backend == "llm" else backend

    @property
    def effective_support_backend(self) -> str:
        backend = self.support_ai_backend or self.ai_backend
        return "claude" if backend == "llm" else backend

    consumer_queue: str = "claim-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
