"""Request/response models — specs/api-spec.md."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from document_service.domain.entities import Document
from document_service.domain.rules import DocType


class VerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_valid: bool
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class IssueOut(BaseModel):
    code: str
    message: str
    field: str | None


class DocumentStaffView(BaseModel):
    """Staff-only detail (DOC-BR-12)."""

    detected_type: str | None
    extracted_fields: dict[str, str]
    issues: list[IssueOut]
    duplicate_document: bool
    validated_by: str | None
    validated_at: datetime | None
    uploaded_by: str
    notes: list[dict]


class DocumentResponse(BaseModel):
    id: str
    claim_id: str
    doc_type: DocType
    original_filename: str
    content_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int
    sha256: str
    validation_status: Literal["VALID", "INVALID", "PENDING", "NOT_REQUIRED"]
    issue_codes: list[str]
    uploaded_at: datetime
    updated_at: datetime
    staff_view: DocumentStaffView | None

    @classmethod
    def of(cls, d: Document, *, staff: bool) -> "DocumentResponse":
        staff_view = None
        if staff:
            staff_view = DocumentStaffView(
                detected_type=d.detected_type,
                extracted_fields=d.extracted_fields,
                issues=[IssueOut(code=i.code, message=i.message, field=i.field) for i in d.issues],
                duplicate_document=d.duplicate_document,
                validated_by=d.validated_by,
                validated_at=d.validated_at,
                uploaded_by=d.uploaded_by,
                notes=d.notes,
            )
        return cls(
            id=d.id,
            claim_id=d.claim_id,
            doc_type=d.doc_type,
            original_filename=d.original_filename,
            content_type=d.content_type,  # type: ignore[arg-type]
            size_bytes=d.size_bytes,
            sha256=d.sha256,
            validation_status=d.validation_status.value,  # type: ignore[arg-type]
            issue_codes=d.current_issue_codes,
            uploaded_at=d.created_at,
            updated_at=d.updated_at,
            staff_view=staff_view,
        )


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


class HealthResponse(BaseModel):
    status: str
    service: str | None = None
