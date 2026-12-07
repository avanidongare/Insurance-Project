"""Unit test: LLM validation falls back to the rules validator (DOC-BR-18, AC-DOC-20)."""

from datetime import date

from document_service.infrastructure.validator import AgentDocumentValidator


class _BrokenLLM:
    backend_name = "azure_openai"
    model = "gpt-4o"

    def complete_json(self, system: str, user: str, output_model: type) -> object:
        raise TimeoutError("Azure OpenAI did not answer")


def test_llm_failure_still_validates_with_rules() -> None:
    validator = AgentDocumentValidator("llm", llm=_BrokenLLM())
    outcome = validator.validate(
        doc_type="FIR",
        filename="fir.pdf",
        content_type="application/pdf",
        size_bytes=2048,
        text="FIRST INFORMATION REPORT\nPolice Station: Shivajinagar\nFIR No: MH/SHV/2026/552\nDate: 2026-06-10",
        incident_date=date(2026, 6, 10),
        vehicle_registration="MH12CD4321",
    )
    assert outcome.is_valid is True  # not left PENDING
    assert outcome.validated_by.startswith("ai:")
