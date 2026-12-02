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

    ai_backend: Literal["rules", "claude", "off"] = "rules"

    consumer_queue: str = "document-service.events"
    consumer_max_attempts: int = Field(default=3, ge=1, le=10)
