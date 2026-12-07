"""Common plumbing for AI agents: response metadata, prompt loading, LLM backend, cost accounting."""

import contextlib
import json
import logging
import os
import re
import string
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

logger = logging.getLogger("insurance.ai")

DEFAULT_MODEL = "claude-opus-5-5"
# USD per million tokens (input, output). Keep in sync with the provider's price list.
MODEL_PRICING_USD_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    # Azure OpenAI in Microsoft Foundry, Global Standard. Dated versions (gpt-4o-2024-11-20) are priced by family.
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
}


@dataclass(slots=True)
class ResponseMetadata:
    component: str
    backend: str
    prompt_version: str
    latency_ms: float = 0.0
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    guard_violations: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AgentResponse[T: BaseModel]:
    output: T
    metadata: ResponseMetadata


@dataclass(frozen=True, slots=True)
class Prompt:
    version: str
    system: str
    user_template: str


def load_prompt(component_dir: Path) -> Prompt:
    """Parse ``prompt.md``: ``prompt_version`` front-matter + system / user blocks between HTML-comment markers."""
    text = (component_dir / "prompt.md").read_text(encoding="utf-8")
    version = re.search(r"^prompt_version:\s*(\S+)", text, re.MULTILINE)

    def _block(name: str) -> str:
        match = re.search(rf"<!-- {name}:start -->\s*(.*?)\s*<!-- {name}:end -->", text, re.DOTALL)
        if not match:
            raise ValueError(f"prompt.md in {component_dir} has no '{name}' block")
        return match.group(1).strip()

    prompt = Prompt(version.group(1) if version else "unversioned", _block("system"), _block("user"))
    validate_prompt_template(prompt, component_dir)
    return prompt


class PromptTemplateInvalid(ValueError):
    """skill.md AI-GUARD-01 step 1: a prompt.md that must not reach a model."""


_PROMPT_VERSION = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-v\d+\.\d+\.\d+$")


def validate_prompt_template(prompt: Prompt, where: object = "prompt") -> None:
    """AI-GUARD-01 step 1: versioned, both blocks present, untrusted-data rule stated, placeholders parse."""
    problems = []
    if not _PROMPT_VERSION.fullmatch(prompt.version):
        problems.append(f"prompt_version {prompt.version!r} is not <name>-vMAJOR.MINOR.PATCH")
    if not prompt.system.strip() or not prompt.user_template.strip():
        problems.append("system and user blocks must not be empty")
    if "untrusted" not in prompt.system.lower():
        problems.append("the system block must state that the tagged input is untrusted data")
    try:
        fields = [f for _, f, _, _ in string.Formatter().parse(prompt.user_template) if f is not None]
    except ValueError as exc:
        problems.append(f"user template does not parse: {exc}")
    else:
        if any(not f.isidentifier() for f in fields):
            problems.append("user template placeholders must be plain names")
    if problems:
        raise PromptTemplateInvalid(f"{where}: " + "; ".join(problems))


def wrap_untrusted(label: str, text: str) -> str:
    """SEC-11: delimit untrusted text so the model treats it as data. Strips look-alike closing tags."""
    cleaned = re.sub(rf"</?\s*{label}\s*>", "", text or "", flags=re.IGNORECASE)
    return f"<{label}>\n{cleaned}\n</{label}>"


def _price(model: str) -> tuple[float, float]:
    """Exact model id, else the longest family prefix (``gpt-4o-2024-11-20`` -> ``gpt-4o``, not ``gpt-4o-mini``)."""
    if model in MODEL_PRICING_USD_PER_MTOK:
        return MODEL_PRICING_USD_PER_MTOK[model]
    families = [name for name in MODEL_PRICING_USD_PER_MTOK if model.startswith(f"{name}-")]
    return MODEL_PRICING_USD_PER_MTOK[max(families, key=len)] if families else (0.0, 0.0)


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = _price(model)
    return round(input_tokens * price_in / 1e6 + output_tokens * price_out / 1e6, 6)


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema adapted for structured outputs: closed objects, all properties required."""
    schema = model.model_json_schema()

    def _close(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"])
            for key in ("title", "default", "maximum", "minimum", "maxLength", "minLength", "maxItems"):
                node.pop(key, None)
            for value in node.values():
                _close(value)
        elif isinstance(node, list):
            for item in node:
                _close(item)

    _close(schema)
    return schema


class LLMRefusal(RuntimeError):
    pass


@dataclass(slots=True)
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int
    output_tokens: int


FOUNDRY_SCOPE = "https://ai.azure.com/.default"  # Microsoft Entra ID scope for Claude in Microsoft Foundry


class ClaudeJSONClient:
    """Calls Claude with a JSON-schema constrained output. Opt-in via ``AI_BACKEND=claude``.

    ``provider="anthropic"`` uses the Claude API (server-side refusal fallbacks). ``provider="foundry"`` uses Claude in
    Microsoft Foundry: ``model`` is the deployment name, the endpoint comes from ``foundry_resource`` /
    ``foundry_base_url`` (or ANTHROPIC_FOUNDRY_RESOURCE / ANTHROPIC_FOUNDRY_BASE_URL), auth is ANTHROPIC_FOUNDRY_API_KEY
    or, when that is unset, Microsoft Entra ID. Foundry has no server-side fallbacks, so ``fallback_model`` (another
    deployment) is wired through the SDK's client-side refusal-fallback middleware instead.
    """

    def __init__(
        self,
        model: str | None = None,
        effort: str = "low",
        client: Any = None,
        *,
        provider: str = "anthropic",
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        max_tokens: int = 16000,  # thinking is always on for current models and counts toward this cap
        foundry_resource: str | None = None,
        foundry_base_url: str | None = None,
        fallback_model: str | None = None,
    ) -> None:
        if provider not in {"anthropic", "foundry"}:
            raise ValueError(f"unknown LLM provider {provider!r}")
        self.provider = provider
        self.model = model or os.environ.get("AI_MODEL", DEFAULT_MODEL)
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallback_model = fallback_model if provider == "foundry" else None
        self._fallback_state: Any = None  # one BetaFallbackState per call: each coverage check is its own conversation
        if client is None:
            options: dict[str, Any] = {}
            if timeout_seconds is not None:
                options["timeout"] = timeout_seconds
            if max_retries is not None:
                options["max_retries"] = max_retries
            client = (
                _foundry_client(options, foundry_resource, foundry_base_url, self.fallback_model)
                if provider == "foundry"
                else _anthropic_client(options)
            )
            if self.fallback_model:
                import anthropic

                self._fallback_state = anthropic.BetaFallbackState
        self._client = client

    def complete_json(self, system: str, user: str, output_model: type[BaseModel]) -> LLMResult:
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": strict_json_schema(output_model)},
            },
        }
        if self.provider == "anthropic":
            # re-run on a fallback model if a safety classifier declines (server-side, Claude API only)
            response = self._client.beta.messages.create(
                **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        elif self.fallback_model:
            with self._fallback_state() if self._fallback_state else contextlib.nullcontext():
                response = self._client.beta.messages.create(**request)  # the fallback middleware handles beta calls
        else:
            response = self._client.messages.create(**request)
        if response.stop_reason == "refusal":
            raise LLMRefusal("model declined the request")
        if response.stop_reason == "max_tokens":
            raise ValueError("model output was cut off at max_tokens")
        text = "".join(block.text for block in response.content if block.type == "text")
        served_by = getattr(response, "model", None)
        return LLMResult(
            data=json.loads(text),
            model=served_by if isinstance(served_by, str) and served_by else self.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


def _anthropic_client(options: dict[str, Any]) -> Any:
    import anthropic  # optional dependency: pip install "insurance-shared[claude]"

    return anthropic.Anthropic(**options)


def _foundry_client(
    options: dict[str, Any], resource: str | None, base_url: str | None, fallback_model: str | None
) -> Any:
    import anthropic  # optional dependency: pip install "insurance-shared[claude]"

    if resource:
        options["resource"] = resource
    if base_url:
        options["base_url"] = base_url
    if not os.environ.get("ANTHROPIC_FOUNDRY_API_KEY"):
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider  # optional: azure-identity

        options["azure_ad_token_provider"] = get_bearer_token_provider(DefaultAzureCredential(), FOUNDRY_SCOPE)
    if fallback_model:
        options["middleware"] = [anthropic.BetaRefusalFallbackMiddleware([{"model": fallback_model}])]
    return anthropic.AnthropicFoundry(**options)


AZURE_OPENAI_SCOPE = "https://cognitiveservices.azure.com/.default"  # Microsoft Entra ID scope for Azure OpenAI
AZURE_OPENAI_API_VERSION = "2024-10-21"  # GA version with strict json_schema structured outputs


class AzureOpenAIJSONClient:
    """Same contract as ``ClaudeJSONClient`` for an Azure OpenAI chat deployment (e.g. GPT-4o in Microsoft Foundry).

    ``deployment`` is the Foundry deployment name. Auth: AZURE_OPENAI_API_KEY, or Microsoft Entra ID when it is unset.
    Output is constrained with a strict JSON schema; the caller still validates it with the Pydantic model.
    """

    backend_name = "azure_openai"

    def __init__(
        self,
        deployment: str,
        *,
        endpoint: str | None = None,
        api_version: str | None = None,
        client: Any = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        max_tokens: int = 2048,
    ) -> None:
        if not deployment:
            raise ValueError("Azure OpenAI needs the deployment name (COVERAGE_AI_MODEL)")
        self.model = deployment
        self.max_tokens = max_tokens
        if client is None:
            from openai import AzureOpenAI  # optional dependency: pip install openai

            options: dict[str, Any] = {
                "api_version": api_version or os.environ.get("OPENAI_API_VERSION") or AZURE_OPENAI_API_VERSION
            }
            if endpoint:
                options["azure_endpoint"] = endpoint
            if timeout_seconds is not None:
                options["timeout"] = timeout_seconds
            if max_retries is not None:
                options["max_retries"] = max_retries
            if not os.environ.get("AZURE_OPENAI_API_KEY"):
                from azure.identity import DefaultAzureCredential, get_bearer_token_provider  # optional: azure-identity

                options["azure_ad_token_provider"] = get_bearer_token_provider(
                    DefaultAzureCredential(), AZURE_OPENAI_SCOPE
                )
            client = AzureOpenAI(**options)
        self._client = client

    def complete_json(self, system: str, user: str, output_model: type[BaseModel]) -> LLMResult:
        try:
            response = self._create(system, user, output_model)
        except Exception as exc:
            if getattr(exc, "code", None) == "content_filter":  # 400: the prompt itself was blocked (e.g. injection)
                raise LLMRefusal("Azure content filter blocked the prompt") from exc
            raise
        return self._result(response)

    def _create(self, system: str, user: str, output_model: type[BaseModel]) -> Any:
        return self._client.chat.completions.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=0,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": output_model.__name__,
                    "schema": strict_json_schema(output_model),
                    "strict": True,
                },
            },
        )

    def _result(self, response: Any) -> LLMResult:
        choice = response.choices[0]
        if getattr(choice.message, "refusal", None):
            raise LLMRefusal("model declined the request")
        if choice.finish_reason == "length":
            raise ValueError("model output was cut off at max_tokens")
        if choice.finish_reason == "content_filter":
            raise LLMRefusal("Azure content filter blocked the response")
        served_by = getattr(response, "model", None)
        return LLMResult(
            data=json.loads(choice.message.content or ""),
            model=served_by if isinstance(served_by, str) and served_by else self.model,
            input_tokens=response.usage.prompt_tokens,
            output_tokens=response.usage.completion_tokens,
        )


class JSONLLMClient(Protocol):
    """What the agents need from an LLM: one schema-constrained JSON completion."""

    model: str

    def complete_json(self, system: str, user: str, output_model: type[BaseModel]) -> LLMResult: ...


LLM_PROVIDERS = ("anthropic", "foundry", "azure_openai")
DEFAULT_LLM_TIMEOUT_SECONDS = 15.0


def default_llm_client(
    *,
    provider: str | None = None,
    model: str | None = None,
    timeout_seconds: float | None = None,
    max_retries: int = 1,
    effort: str = "low",
    azure_endpoint: str | None = None,
) -> JSONLLMClient:
    """skill.md AI-PROV-01: the LLM client every agent uses unless one is injected.

    ``AI_PROVIDER`` picks the service (anthropic | foundry | azure_openai), ``AI_MODEL`` the model or deployment name,
    ``AI_LLM_TIMEOUT_SECONDS`` the per-call timeout. Arguments override the environment.
    """
    provider = (provider or os.environ.get("AI_PROVIDER") or "anthropic").lower()
    if provider not in LLM_PROVIDERS:
        raise ValueError(f"unknown AI_PROVIDER {provider!r}; expected one of {', '.join(LLM_PROVIDERS)}")
    model = model or os.environ.get("AI_MODEL") or None
    if timeout_seconds is None:
        timeout_seconds = float(os.environ.get("AI_LLM_TIMEOUT_SECONDS") or DEFAULT_LLM_TIMEOUT_SECONDS)
    from insurance_ai.guardrails import GuardedLLMClient  # AI-GUARD-01 around every client (import cycle otherwise)

    if provider == "azure_openai":
        if not model:
            raise ValueError("AI_PROVIDER=azure_openai needs AI_MODEL = the deployment name (e.g. gpt-4o)")
        return GuardedLLMClient(
            AzureOpenAIJSONClient(
                model,
                endpoint=azure_endpoint or os.environ.get("AZURE_OPENAI_ENDPOINT") or None,
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
            )
        )
    inner = ClaudeJSONClient(
        model=model,
        effort=effort,
        provider=provider,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        foundry_resource=os.environ.get("ANTHROPIC_FOUNDRY_RESOURCE") or None,
        foundry_base_url=os.environ.get("ANTHROPIC_FOUNDRY_BASE_URL") or None,
    )
    return GuardedLLMClient(inner)


def llm_backend_name(llm: object, backend: str) -> str:
    """The provider that answers (e.g. ``azure_openai``) on the LLM path, else the backend itself."""
    return getattr(llm, "backend_name", backend) if backend == "claude" else backend


def resolve_backend(backend: str | None) -> str:
    value = (backend or os.environ.get("AI_BACKEND", "rules")).lower()
    if value == "llm":  # provider-neutral name; "claude" kept as the internal value (skill.md AI-PROV-01)
        value = "claude"
    if value not in {"rules", "claude"}:
        raise ValueError(f"unknown AI backend {value!r}")
    return value


def timed[R](fn: Callable[[], R]) -> tuple[R, float]:
    start = time.perf_counter()
    result = fn()
    return result, round((time.perf_counter() - start) * 1000, 3)
