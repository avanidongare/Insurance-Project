"""Unit tests for the shared LLM provider factory (skill.md AI-PROV-01)."""

from decimal import Decimal

import pytest

from insurance_ai.base import (
    AzureOpenAIJSONClient,
    ClaudeJSONClient,
    LLMResult,
    cost_usd,
    default_llm_client,
    resolve_backend,
)
from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput
from insurance_ai.document_validation import DocumentValidationAgent
from insurance_ai.fraud_detection import FraudDetectionAgent
from insurance_ai.guardrails import GuardedLLMClient


def test_llm_is_an_alias_of_the_llm_path() -> None:
    assert resolve_backend("llm") == "claude"
    assert resolve_backend("LLM") == "claude"
    with pytest.raises(ValueError):
        resolve_backend("gpt")


def test_env_selects_azure_openai_for_every_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "azure_openai")
    monkeypatch.setenv("AI_MODEL", "gpt-4o")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com/")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")
    client = default_llm_client()
    assert isinstance(client, GuardedLLMClient)  # AI-GUARD-01: every factory-built client is guarded
    assert isinstance(client.inner, AzureOpenAIJSONClient) and client.model == "gpt-4o"
    for agent in (ClaimClassificationAgent("llm"), DocumentValidationAgent("llm"), FraudDetectionAgent("llm")):
        assert isinstance(agent._llm, GuardedLLMClient) and isinstance(agent._llm.inner, AzureOpenAIJSONClient)


def test_azure_needs_a_deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_MODEL", raising=False)
    with pytest.raises(ValueError, match="deployment"):
        default_llm_client(provider="azure_openai")


def test_default_and_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert isinstance(default_llm_client().inner, ClaudeJSONClient)
    with pytest.raises(ValueError, match="AI_PROVIDER"):
        default_llm_client(provider="openrouter")


def test_gpt4o_is_priced_by_family() -> None:
    assert cost_usd("gpt-4o-2024-11-20", 1_000_000, 1_000_000) == pytest.approx(12.50)
    assert cost_usd("gpt-4o-mini-2024-07-18", 1_000_000, 1_000_000) == pytest.approx(0.75)
    assert cost_usd("unknown-model", 1000, 1000) == 0.0


class _AzureStub:
    backend_name = "azure_openai"
    model = "gpt-4o"

    def complete_json(self, system: str, user: str, output_model: type) -> LLMResult:
        data = {
            "category": "THEFT",
            "severity": "HIGH",
            "fir_required": True,
            "confidence": 0.9,
            "rationale": "Vehicle taken from outside the shop.",
            "evidence": ["stolen"],
        }
        return LLMResult(data, "gpt-4o-2024-11-20", 1000, 100)


def test_metadata_records_the_answering_provider_and_cost() -> None:
    response = ClaimClassificationAgent("llm", llm=_AzureStub()).classify(
        ClaimClassificationInput(
            description="My scooter was stolen from outside the shop.",
            claim_amount=Decimal("45000.00"),
            policy_type="COMPREHENSIVE",
            fir_number=None,
        )
    )
    assert response.metadata.backend == "azure_openai"
    assert response.metadata.cost_usd == pytest.approx(0.0035)


class _FilteredError(Exception):
    code = "content_filter"


class _FilteringClient:
    class chat:
        class completions:
            @staticmethod
            def create(**_: object) -> object:
                raise _FilteredError("400 content management policy")


def test_azure_content_filter_is_a_refusal() -> None:
    """A prompt blocked by Azure's content filter (e.g. an injection attempt) is a refusal -> service fallback."""
    from insurance_ai.base import LLMRefusal
    from insurance_ai.document_validation.schemas import DocumentExtraction

    client = AzureOpenAIJSONClient("gpt-4o", client=_FilteringClient())
    with pytest.raises(LLMRefusal, match="content filter"):
        client.complete_json("system", "user", DocumentExtraction)
