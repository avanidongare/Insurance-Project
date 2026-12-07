"""Ports implemented by the infrastructure layer."""

from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol, Self

from document_service.domain.entities import ClaimProjection, Document, ValidationOutcome
from insurance_shared.messaging.envelope import EventEnvelope

Clock = Callable[[], datetime]


class DocumentStorage(Protocol):
    """Binary store (local filesystem now; S3/Blob later) — skill.md §7."""

    def save(self, key: str, data: bytes) -> None: ...

    def read(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...

    def is_writable(self) -> bool: ...


class TextExtractor(Protocol):
    def extract(self, content_type: str, data: bytes) -> str: ...


class DocumentValidator(Protocol):
    """Document Validation Agent (advisory, DOC-BR-09)."""

    def validate(
        self,
        *,
        doc_type: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        text: str,
        incident_date: date | None,
        vehicle_registration: str | None,
        document_id: str | None = None,
    ) -> ValidationOutcome: ...


class DocumentRepository(Protocol):
    def get(self, document_id: str) -> Document | None: ...

    def add(self, document: Document) -> None: ...

    def save(self, document: Document) -> None: ...

    def list_for_claim(self, claim_id: str) -> list[Document]: ...

    def count_for_claim(self, claim_id: str) -> int: ...

    def exists_on_claim(self, claim_id: str, sha256: str) -> bool: ...

    def exists_on_other_claim(self, claim_id: str, sha256: str) -> bool: ...


class ClaimProjectionRepository(Protocol):
    def get(self, claim_id: str) -> ClaimProjection | None: ...

    def upsert(self, claim: ClaimProjection) -> None: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    documents: DocumentRepository
    claims: ClaimProjectionRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...
