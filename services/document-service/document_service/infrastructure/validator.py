"""Adapter: insurance_ai Document Validation Agent -> DocumentValidator port (DOC-BR-09)."""

from datetime import date

from document_service.domain.entities import Issue, ValidationOutcome
from insurance_ai.document_validation import DocumentValidationAgent, DocumentValidationInput


class AgentDocumentValidator:
    def __init__(self, backend: str | None = None) -> None:
        self._agent = DocumentValidationAgent(backend=backend)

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
    ) -> ValidationOutcome:
        response = self._agent.validate(
            DocumentValidationInput(
                declared_type=doc_type,
                filename=filename,
                mime_type=content_type,
                size_bytes=size_bytes,
                content_text=text[:100_000],
                incident_date=incident_date,
                vehicle_registration=vehicle_registration,
            )
        )
        out = response.output
        return ValidationOutcome(
            is_valid=out.is_valid,
            detected_type=out.detected_type.value if out.detected_type else None,
            issues=[Issue(code=i.code.value, message=i.message, field=i.field) for i in out.issues],
            extracted_fields=dict(out.extracted_fields),
            validated_by=f"ai:{response.metadata.prompt_version}",
        )
