from typing import Literal

from pydantic import Field

from document_service import SERVICE_NAME
from insurance_shared.config import BaseServiceSettings


class DocumentSettings(BaseServiceSettings):
    service_name: str = SERVICE_NAME
    database_url: str = "sqlite:///./data/document.db"
    document_root: str = "./data/documents"

    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)  # DOC-BR-03
    max_documents_per_claim: int = Field(default=20, ge=1, le=200)  # DOC-BR-07

    ai_backend: Literal["rules", "llm", "claude", "off"] = "rules"
    # skill.md AI-PROV-01: LLM service + model / deployment name (e.g. azure_openai + gpt-4o); claude = llm.
    ai_provider: Literal["anthropic", "foundry", "azure_openai"] = "anthropic"
    ai_model: str | None = None
    azure_openai_endpoint: str | None = None  # key: AZURE_OPENAI_API_KEY, else Microsoft Entra ID

    consumer_queue: str = "document-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
