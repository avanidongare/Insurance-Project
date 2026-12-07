"""Aggregates: Document and the local ClaimProjection."""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from document_service.domain.rules import DocType, ValidationStatus

CLOSED_STATUS = "CLOSED"


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(slots=True)
class ClaimProjection:
    """Read model of a claim, fed by claim-service events (DOC-BR-14)."""

    claim_id: str
    claim_number: str
    customer_id: str
    incident_date: date
    vehicle_registration: str | None
    status: str
    updated_at: datetime
    injury_involved: bool = False  # v1.1, DOC-BR-16

    @property
    def is_closed(self) -> bool:
        return self.status == CLOSED_STATUS


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    message: str
    field: str | None = None


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    is_valid: bool
    detected_type: str | None
    issues: list[Issue]
    extracted_fields: dict[str, str]
    validated_by: str


@dataclass(slots=True)
class Document:
    id: str
    claim_id: str
    customer_id: str
    uploaded_by: str
    doc_type: DocType
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    storage_key: str
    duplicate_document: bool
    created_at: datetime
    updated_at: datetime
    validation_status: ValidationStatus = ValidationStatus.PENDING
    detected_type: str | None = None
    issues: list[Issue] = field(default_factory=list)
    extracted_fields: dict[str, str] = field(default_factory=dict)
    notes: list[dict] = field(default_factory=list)
    validated_by: str | None = None
    validated_at: datetime | None = None
    version: int = 1

    @property
    def publishes_validation(self) -> bool:
        """DOC-BR-13: only decided outcomes are published."""
        return self.validation_status in (ValidationStatus.VALID, ValidationStatus.INVALID)

    @property
    def current_issue_codes(self) -> list[str]:
        """Issue codes that still apply (a human VALID decision supersedes AI findings)."""
        if self.validation_status is ValidationStatus.VALID:
            return []
        return sorted({i.code for i in self.issues})

    def apply_ai_outcome(self, outcome: ValidationOutcome, now: datetime) -> None:
        """DOC-BR-09."""
        self.validation_status = ValidationStatus.VALID if outcome.is_valid else ValidationStatus.INVALID
        self.detected_type = outcome.detected_type
        self.issues = list(outcome.issues)
        self.extracted_fields = dict(outcome.extracted_fields)
        self.validated_by = outcome.validated_by
        self.validated_at = now

    def verify_manually(self, is_valid: bool, note: str, actor_id: str, now: datetime) -> None:
        """DOC-BR-10: a human decision overrides the AI (BR-13); AI findings are kept for audit."""
        self.validation_status = ValidationStatus.VALID if is_valid else ValidationStatus.INVALID
        self.validated_by = actor_id
        self.validated_at = now
        self.notes.append({"by": actor_id, "at": now.isoformat(), "is_valid": is_valid, "note": note})
        self.version += 1
        self.updated_at = now
