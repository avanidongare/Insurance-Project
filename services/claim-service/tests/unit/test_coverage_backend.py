"""CLM-BR-26/27/28 / AC-CLM-28..30: the coverage check's own backend and LLM provider (scenarios #29-#31)."""

import sys
import types

import pytest

from claim_service.config import ClaimSettings
from claim_service.main import build_coverage_agent, create_app


@pytest.fixture
def fake_anthropic(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Stand-in for the optional ``anthropic`` package: records client options, never calls the network."""
    created: list[dict] = []

    class Anthropic:
        def __init__(self, **options: object) -> None:
            created.append({"client": type(self).__name__, **options})

    class AnthropicFoundry(Anthropic):
        pass

    class BetaRefusalFallbackMiddleware:
        def __init__(self, fallbacks: list[dict]) -> None:
            self.fallbacks = fallbacks

    class BetaFallbackState:
        def __enter__(self) -> None:
            return None

        def __exit__(self, *exc: object) -> None:
            return None

    monkeypatch.setitem(
        sys.modules,
        "anthropic",
        types.SimpleNamespace(
            Anthropic=Anthropic,
            AnthropicFoundry=AnthropicFoundry,
            BetaRefusalFallbackMiddleware=BetaRefusalFallbackMiddleware,
            BetaFallbackState=BetaFallbackState,
        ),
    )
    return created


@pytest.fixture
def fake_entra(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Stand-in for ``azure.identity``: records the token scope requested for Foundry."""
    scopes: list[tuple] = []

    class DefaultAzureCredential:
        pass

    def get_bearer_token_provider(credential: object, *scope: str):  # type: ignore[no-untyped-def]
        scopes.append((type(credential).__name__, *scope))
        return lambda: "entra-token"

    monkeypatch.setitem(
        sys.modules,
        "azure.identity",
        types.SimpleNamespace(
            DefaultAzureCredential=DefaultAzureCredential, get_bearer_token_provider=get_bearer_token_provider
        ),
    )
    monkeypatch.setitem(sys.modules, "azure", types.ModuleType("azure"))
    return scopes


def _settings(**overrides: object) -> ClaimSettings:
    return ClaimSettings(database_url="sqlite:///:memory:", **overrides)  # type: ignore[arg-type]


def test_unset_coverage_backend_follows_ai_backend() -> None:
    agent = build_coverage_agent(_settings(ai_backend="rules"))
    assert agent is not None and agent.backend == "rules" and agent.model is None


def test_ai_backend_off_disables_unless_coverage_backend_is_set(fake_anthropic: list[dict]) -> None:
    assert build_coverage_agent(_settings(ai_backend="off")) is None
    assert build_coverage_agent(_settings(coverage_check_enabled=False, coverage_ai_backend="claude")) is None
    agent = build_coverage_agent(_settings(ai_backend="off", coverage_ai_backend="claude"))
    assert agent is not None and agent.backend == "claude"


def test_claude_for_coverage_with_bounded_client(fake_anthropic: list[dict]) -> None:
    agent = build_coverage_agent(
        _settings(
            coverage_ai_backend="claude",
            coverage_ai_model="claude-sonnet-5-5",
            coverage_ai_effort="high",
            coverage_llm_timeout_seconds=9,
        )
    )
    assert agent is not None and agent.backend == "claude"
    assert agent.model == "claude-sonnet-5-5"
    assert agent._llm.effort == "high"  # type: ignore[union-attr]
    assert fake_anthropic == [{"client": "Anthropic", "timeout": 9.0, "max_retries": 1}]


def test_default_model_and_effort(fake_anthropic: list[dict], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AI_MODEL", raising=False)
    agent = build_coverage_agent(_settings(coverage_ai_backend="claude"))
    assert agent is not None and agent.model == "claude-opus-5-5"
    assert agent._llm.effort == "medium"  # type: ignore[union-attr]


def test_only_coverage_uses_claude_in_the_app(fake_anthropic: list[dict]) -> None:
    app = create_app(_settings(ai_backend="rules", coverage_ai_backend="claude"))
    service = app.state.claim_service
    assert service._classifier._agent.backend == "rules"
    assert service._coverage._agent.backend == "claude"
    assert len(fake_anthropic) == 1  # one LLM client, for the coverage agent only


# --------------------------------------------------------------------------- Microsoft Foundry (CLM-BR-27)
def test_foundry_with_api_key(fake_anthropic: list[dict], fake_entra: list[tuple], monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ANTHROPIC_FOUNDRY_API_KEY", "test-key")
    agent = build_coverage_agent(
        _settings(
            coverage_ai_backend="claude",
            coverage_ai_provider="foundry",
            anthropic_foundry_resource="my-foundry",
            coverage_ai_model="claude-opus-coverage",  # deployment name
        )
    )
    assert agent is not None and agent.model == "claude-opus-coverage"
    assert fake_anthropic == [
        {"client": "AnthropicFoundry", "timeout": 15.0, "max_retries": 1, "resource": "my-foundry"}
    ]  # the SDK reads the key from ANTHROPIC_FOUNDRY_API_KEY itself
    assert fake_entra == []


def test_foundry_without_key_uses_entra_id_and_optional_fallback(
    fake_anthropic: list[dict], fake_entra: list[tuple], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_FOUNDRY_API_KEY", raising=False)
    build_coverage_agent(
        _settings(
            coverage_ai_backend="claude",
            coverage_ai_provider="foundry",
            anthropic_foundry_base_url="https://my-foundry.services.ai.azure.com/anthropic/",
            coverage_ai_fallback_model="claude-sonnet-coverage",
        )
    )
    assert fake_entra == [("DefaultAzureCredential", "https://ai.azure.com/.default")]
    (options,) = fake_anthropic
    assert options["client"] == "AnthropicFoundry"
    assert options["base_url"] == "https://my-foundry.services.ai.azure.com/anthropic/"
    assert options["azure_ad_token_provider"]() == "entra-token"
    (middleware,) = options["middleware"]
    assert middleware.fallbacks == [{"model": "claude-sonnet-coverage"}]


class _Recorder:
    """Fake SDK client: records which endpoint was called and with what."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        text = types.SimpleNamespace(type="text", text='{"ok": true}')
        usage = types.SimpleNamespace(input_tokens=10, output_tokens=5)
        reply = types.SimpleNamespace(stop_reason="end_turn", content=[text], usage=usage, model="claude-opus-5-5")
        self.messages = types.SimpleNamespace(create=lambda **kw: self._record("messages", kw, reply))
        self.beta = types.SimpleNamespace(
            messages=types.SimpleNamespace(create=lambda **kw: self._record("beta", kw, reply))
        )

    def _record(self, endpoint: str, kwargs: dict, reply: object) -> object:
        self.calls.append((endpoint, kwargs))
        return reply


@pytest.mark.parametrize(
    ("provider", "fallback", "endpoint", "server_fallbacks"),
    [
        ("anthropic", None, "beta", True),
        ("foundry", None, "messages", False),
        ("foundry", "claude-sonnet-coverage", "beta", False),
    ],
)
def test_request_shape_per_provider(provider: str, fallback: str | None, endpoint: str, server_fallbacks: bool) -> None:
    from pydantic import BaseModel

    from insurance_ai.base import ClaudeJSONClient

    class Out(BaseModel):
        ok: bool

    recorder = _Recorder()
    llm = ClaudeJSONClient("dep-1", "medium", client=recorder, provider=provider, fallback_model=fallback)
    result = llm.complete_json("sys", "user", Out)
    ((called, kwargs),) = recorder.calls
    assert called == endpoint
    assert ("fallbacks" in kwargs) is server_fallbacks and ("betas" in kwargs) is server_fallbacks
    assert kwargs["model"] == "dep-1" and kwargs["output_config"]["effort"] == "medium"
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert result.data == {"ok": True} and result.model == "claude-opus-5-5"  # priced by the model that served it


# --------------------------------------------------------------------------- Azure OpenAI / GPT-4o (CLM-BR-28)
@pytest.fixture
def fake_openai(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    created: list[dict] = []

    class AzureOpenAI:
        def __init__(self, **options: object) -> None:
            created.append(options)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(AzureOpenAI=AzureOpenAI))
    return created


AOAI = {
    "coverage_ai_backend": "llm",
    "coverage_ai_provider": "azure_openai",
    "azure_openai_endpoint": "https://my-foundry.openai.azure.com/",
    "coverage_ai_model": "gpt-4o",
}


def test_azure_openai_with_key(fake_openai: list[dict], fake_entra: list[tuple], monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("OPENAI_API_VERSION", raising=False)
    agent = build_coverage_agent(_settings(ai_backend="rules", **AOAI))
    assert agent is not None and agent.backend == "claude" and agent.model == "gpt-4o"  # "claude" = the LLM path
    assert fake_openai == [
        {
            "api_version": "2024-10-21",
            "azure_endpoint": "https://my-foundry.openai.azure.com/",
            "timeout": 15.0,
            "max_retries": 1,
        }
    ]
    assert fake_entra == []


def test_azure_openai_without_key_uses_entra_id(fake_openai: list[dict], fake_entra: list[tuple], monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("AZURE_OPENAI_API_KEY", raising=False)
    build_coverage_agent(_settings(**AOAI, openai_api_version="2025-01-01-preview"))
    assert fake_entra == [("DefaultAzureCredential", "https://cognitiveservices.azure.com/.default")]
    (options,) = fake_openai
    assert options["api_version"] == "2025-01-01-preview" and options["azure_ad_token_provider"]() == "entra-token"


def test_azure_openai_needs_a_deployment_name(fake_openai: list[dict]) -> None:
    with pytest.raises(ValueError, match="deployment name"):
        build_coverage_agent(_settings(**{**AOAI, "coverage_ai_model": None}))


class _ChatRecorder:
    def __init__(self, content: str = '{"ok": true}', finish: str = "stop", refusal: str | None = None) -> None:
        self.calls: list[dict] = []
        message = types.SimpleNamespace(content=content, refusal=refusal)
        choice = types.SimpleNamespace(message=message, finish_reason=finish)
        usage = types.SimpleNamespace(prompt_tokens=30, completion_tokens=8)
        reply = types.SimpleNamespace(choices=[choice], usage=usage, model="gpt-4o-2024-11-20")
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **kw: self._rec(kw, reply)))

    def _rec(self, kwargs: dict, reply: object) -> object:
        self.calls.append(kwargs)
        return reply


def test_azure_openai_request_shape_and_failures() -> None:
    from pydantic import BaseModel

    from insurance_ai.base import AzureOpenAIJSONClient, LLMRefusal

    class Out(BaseModel):
        ok: bool

    rec = _ChatRecorder()
    result = AzureOpenAIJSONClient("gpt-4o", client=rec).complete_json("sys", "user", Out)
    (kwargs,) = rec.calls
    assert kwargs["model"] == "gpt-4o" and kwargs["temperature"] == 0
    assert [m["role"] for m in kwargs["messages"]] == ["system", "user"]
    fmt = kwargs["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False
    assert result.data == {"ok": True} and result.model == "gpt-4o-2024-11-20"
    assert (result.input_tokens, result.output_tokens) == (30, 8)

    with pytest.raises(LLMRefusal):
        AzureOpenAIJSONClient("gpt-4o", client=_ChatRecorder(refusal="I can't help")).complete_json("s", "u", Out)
    with pytest.raises(LLMRefusal):
        AzureOpenAIJSONClient("gpt-4o", client=_ChatRecorder(finish="content_filter")).complete_json("s", "u", Out)
    with pytest.raises(ValueError, match="cut off"):
        AzureOpenAIJSONClient("gpt-4o", client=_ChatRecorder(finish="length")).complete_json("s", "u", Out)


def test_assessment_records_azure_openai_backend() -> None:
    import json
    from decimal import Decimal

    from insurance_ai.base import AzureOpenAIJSONClient
    from insurance_ai.coverage_check import CoverageCheckAgent, CoverageCheckInput, PolicyClause

    answer = {
        "verdict": "LIKELY_COVERED",
        "confidence": 0.8,
        "cited_clauses": ["OD-1"],
        "exclusions_triggered": [],
        "evidence": [],
        "rationale": "OD-1 covers collision damage.",
    }
    llm = AzureOpenAIJSONClient("gpt-4o", client=_ChatRecorder(content=json.dumps(answer)))
    clause = PolicyClause(
        clause_id="OD-1", section="COVER", title="Accidental damage", text="Collision.", categories=["COLLISION"]
    )
    response = CoverageCheckAgent(backend="claude", llm=llm).assess(
        CoverageCheckInput(
            description="I hit a pole while parking",
            category="COLLISION",
            policy_type="COMPREHENSIVE",
            claim_amount=Decimal("1000"),
            clauses=[clause],
        )
    )
    assert response.output.verdict.value == "LIKELY_COVERED"
    assert response.metadata.backend == "azure_openai" and response.metadata.model == "gpt-4o-2024-11-20"
