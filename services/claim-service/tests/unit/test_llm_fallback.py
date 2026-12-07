"""Unit tests: LLM provider wiring and rules fallback (skill.md AI-PROV-01, CLM-BR-13, CLM-BR-36)."""

from decimal import Decimal

import pytest

from claim_service.config import ClaimSettings
from claim_service.infrastructure.classifier import AgentClaimClassifier
from claim_service.main import _agent_llm, build_coverage_agent
from insurance_ai.base import AzureOpenAIJSONClient


class _BrokenLLM:
    backend_name = "azure_openai"
    model = "gpt-4o"

    def complete_json(self, system: str, user: str, output_model: type) -> object:
        raise ConnectionError("endpoint unreachable")


def test_classifier_falls_back_to_rules_when_llm_fails() -> None:
    """CLM-BR-13: an LLM failure still yields the rules triage (THEFT -> FIR recommended)."""
    classifier = AgentClaimClassifier("llm", llm=_BrokenLLM())
    result = classifier.classify(
        description="My car was stolen from the parking lot overnight.",
        amount=Decimal("300000.00"),
        policy_type="COMPREHENSIVE",
        fir_number=None,
    )
    assert result.category == "THEFT" and result.fir_recommended is True


@pytest.fixture
def azure_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")  # client construction only, no call is made


def test_ai_provider_builds_azure_client_for_all_claim_agents(azure_env: None) -> None:
    """AI-PROV-01: AI_PROVIDER + AI_MODEL drive classification, decision and (no override) coverage."""
    settings = ClaimSettings(
        ai_backend="llm",
        ai_provider="azure_openai",
        ai_model="gpt-4o",
        azure_openai_endpoint="https://example.openai.azure.com/",
    )
    llm = _agent_llm(settings, settings.ai_backend)
    assert isinstance(llm.inner, AzureOpenAIJSONClient) and llm.model == "gpt-4o"
    coverage = build_coverage_agent(settings)
    assert coverage is not None and coverage.model == "gpt-4o"
    assert isinstance(coverage._llm.inner, AzureOpenAIJSONClient)  # COVERAGE_AI_PROVIDER unset -> AI_PROVIDER
    assert settings.effective_decision_backend == "claude"  # llm alias -> the agents' LLM path


def test_rules_backend_builds_no_client() -> None:
    assert _agent_llm(ClaimSettings(ai_backend="rules", ai_provider="azure_openai"), "rules") is None


def test_azure_without_deployment_fails_startup(azure_env: None) -> None:
    """Misconfiguration fails start-up, not the first claim."""
    with pytest.raises(ValueError, match="deployment"):
        _agent_llm(ClaimSettings(ai_backend="llm", ai_provider="azure_openai"), "llm")
