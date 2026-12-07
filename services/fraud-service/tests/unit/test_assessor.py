"""Unit tests: agent adapter fallback and category handling (test-scenario #3, AC-FRD-05, 06)."""

from decimal import Decimal

import pytest

from fraud_service.domain.entities import ClaimFacts
from fraud_service.infrastructure.assessor import AgentFraudAssessor
from insurance_ai.fraud_detection import FraudDetectionAgent

THRESHOLD = Decimal("100000.00")


def _facts(**overrides: object) -> ClaimFacts:
    data = {
        "claim_id": "c1",
        "claim_number": "CLM-1",
        "customer_id": "u1",
        "amount": "20000.00",
        "sum_insured": "500000.00",
        "policy_start_date": "2024-01-01",
        "incident_date": "2026-09-01",
        "reported_date": "2026-09-02",
        "has_witness": True,
        "description": "Vehicle was submerged in flood water near the river.",
        "category": "COLLISION",
    } | overrides
    return ClaimFacts.from_event(data)


class Exploding:
    def assess(self, data):  # type: ignore[no-untyped-def]
        raise TimeoutError("model unavailable")


def test_primary_failure_falls_back_to_rules() -> None:
    def factory(backend, thresholds):  # type: ignore[no-untyped-def]
        return Exploding() if backend == "claude" else FraudDetectionAgent("rules", thresholds)

    result = AgentFraudAssessor("claude", THRESHOLD, 70, agent_factory=factory).assess(
        _facts(), duplicate_document=False
    )
    assert result.backend == "rules-fallback"
    assert result.prompt_version.startswith("fraud-detection-v")


def test_rules_failure_raises_for_retry() -> None:
    assessor = AgentFraudAssessor("rules", THRESHOLD, 70, agent_factory=lambda backend, t: Exploding())  # type: ignore[arg-type,return-value]
    with pytest.raises(TimeoutError):
        assessor.assess(_facts(), duplicate_document=False)


def test_null_category_skips_consistency_check() -> None:
    """AC-FRD-05: flood narrative vs declared COLLISION is flagged; no category -> no flag."""
    assessor = AgentFraudAssessor("rules", THRESHOLD, 70)
    declared = assessor.assess(_facts(), duplicate_document=False)
    assert "INCONSISTENT_DESCRIPTION" in {f.code for f in declared.flags}
    unknown = assessor.assess(_facts(category=None), duplicate_document=False)
    assert "INCONSISTENT_DESCRIPTION" not in {f.code for f in unknown.flags}


def test_duplicate_document_adds_flag_and_thresholds_come_from_config() -> None:
    clean = AgentFraudAssessor("rules", THRESHOLD, 70).assess(_facts(category=None), duplicate_document=True)
    assert {f.code for f in clean.flags} == {"DUPLICATE_DOCUMENT"} and clean.risk_score == 30
    strict = AgentFraudAssessor("rules", THRESHOLD, 30).assess(_facts(category=None), duplicate_document=True)
    assert strict.requires_manual_review is True  # score 30 >= configured 30 (BR-04)


def test_fraud_ai_backend_overrides_ai_backend() -> None:
    """AC-FRD-15 (FRD-BR-04): FRAUD_AI_BACKEND=rules keeps scoring off the LLM while AI_BACKEND=llm."""
    from fraud_service.config import FraudSettings
    from fraud_service.main import _llm

    settings = FraudSettings(ai_backend="llm", fraud_ai_backend="rules", ai_provider="azure_openai", ai_model="gpt-4o")
    assert settings.effective_backend == "rules"
    assert _llm(settings) is None
