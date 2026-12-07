"""Adapter: insurance_ai Document Validation Agent -> DocumentValidator port (DOC-BR-09, DOC-BR-18)."""

import logging
from datetime import date

from document_service.domain.entities import Issue, ValidationOutcome
from insurance_ai.base import JSONLLMClient
from insurance_ai.document_validation import DocumentValidationAgent, DocumentValidationInput
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope

logger = logging.getLogger(__name__)


class AgentDocumentValidator:
    """LLM backend (skill.md AI-PROV-01) with the rules validator as fallback (DOC-BR-18)."""

    def __init__(
        self,
        backend: str | None = None,
        llm: JSONLLMClient | None = None,
        recorder: AIAccessRecorder | None = None,  # DOC-BR-19: ai_input audit rows
    ) -> None:
        self._recorder = recorder
        self._agent = DocumentValidationAgent(backend=backend, llm=llm)
        self._rules = self._agent if self._agent.backend == "rules" else DocumentValidationAgent(backend="rules")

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
    ) -> ValidationOutcome:
        data = DocumentValidationInput(
            declared_type=doc_type,
            filename=filename,
            mime_type=content_type,
            size_bytes=size_bytes,
            content_text=text[:100_000],
            incident_date=incident_date,
            vehicle_registration=vehicle_registration,
        )
        try:
            with ai_access_scope(self._recorder, "document", document_id):
                response = self._agent.validate(data)
        except Exception:
            if self._agent is self._rules:
                raise
            logger.warning("LLM document validation failed; using rules fallback", exc_info=True)
            response = self._rules.validate(data)
        out = response.output
        return ValidationOutcome(
            is_valid=out.is_valid,
            detected_type=out.detected_type.value if out.detected_type else None,
            issues=[Issue(code=i.code.value, message=i.message, field=i.field) for i in out.issues],
            extracted_fields=dict(out.extracted_fields),
            validated_by=f"ai:{response.metadata.prompt_version}",
        )
