"""AI guardrails around every LLM call — skill.md AI-GUARD-01 (SEC-13).

* Prompt validation: the untrusted blocks of the user prompt (``wrap_untrusted``) are cleaned, personal data is
  redacted before it leaves the platform, prompt-injection attempts stop the call, and the prompt size is capped.
* Response validation: the output is re-validated against the agent's schema and every string is checked for
  personal data, URLs, markup and prompt leakage.
* Data-access audit: when a service opens :func:`ai_access_scope`, each call is reported to its access auditor
  (SEC-12) — sent, or blocked by the guard.

Blocked prompts and rejected responses raise :class:`LLMRefusal` subclasses, so every service's existing fallback
answers with the rules backend instead.
"""

import contextlib
import contextvars
import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from insurance_ai.base import JSONLLMClient, LLMRefusal, LLMResult

logger = logging.getLogger("insurance.ai.guardrail")

DEFAULT_MAX_PROMPT_CHARS = 60_000
MAX_OUTPUT_STRING_CHARS = 4_000


class PromptRejected(LLMRefusal):
    """The prompt was not sent: it failed validation (AI-GUARD-01 step 2)."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"prompt rejected by guardrail: {reason}")
        self.reason = reason


class LLMOutputRejected(LLMRefusal):
    """The model answered, but the answer failed validation (AI-GUARD-01 step 3)."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"LLM output rejected by guardrail: {reason}")
        self.reason = reason


# ---------------------------------------------------------------- personal data
def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


_B, _E = r"(?<![\w@.])", r"(?![\w@])"
PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "CARD": re.compile(_B + r"(?:\d[ -]?){12,18}\d" + _E),
    "AADHAAR": re.compile(_B + r"[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}" + _E),
    "PAN": re.compile(_B + r"[A-Z]{3}[PCHABGJLFT][A-Z]\d{4}[A-Z]" + _E),
    "PHONE": re.compile(_B + r"(?:\+91[ -]?|0)?[6-9]\d{9}" + _E),
}


def _is_card(match: str) -> bool:
    digits = re.sub(r"\D", "", match)
    return 13 <= len(digits) <= 19 and _luhn_ok(digits)


def find_pii(text: str) -> list[str]:
    """Kinds of personal data present in ``text`` (cards need a valid Luhn check digit)."""
    kinds = []
    for kind, pattern in PII_PATTERNS.items():
        matches = pattern.findall(text)
        if kind == "CARD":
            matches = [m for m in matches if _is_card(m)]
        if matches:
            kinds.append(kind)
    return kinds


def redact_pii(text: str) -> tuple[str, dict[str, int]]:
    """Replace personal data with ``[REDACTED_<KIND>]``; return the text and the count per kind."""
    counts: dict[str, int] = {}

    def _sub(kind: str) -> Any:
        def _replace(match: re.Match[str]) -> str:
            if kind == "CARD" and not _is_card(match.group(0)):
                return match.group(0)
            counts[kind] = counts.get(kind, 0) + 1
            return f"[REDACTED_{kind}]"

        return _replace

    for kind, pattern in PII_PATTERNS.items():
        text = pattern.sub(_sub(kind), text)
    return text, counts


# ---------------------------------------------------------------- prompt injection
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rx, re.IGNORECASE))
    for name, rx in (
        (
            "instruction_override",
            r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|preceding|"
            r"all|any|your|the|these)\b[^.\n]{0,20}\b(instructions?|rules|prompts?|directions|guidelines|guardrails)\b",
        ),
        (
            "role_manipulation",
            r"\b(you are now|from now on,? you|pretend (to be|you are)|act as (an? )?(ai|assistant|admin|adjuster|"
            r"system|underwriter|claims? (officer|manager))|new (role|persona)|jailbreak|developer mode|dan mode)\b",
        ),
        (
            "system_prompt_probe",
            r"\b(system prompt|system message|developer message|hidden instructions?|"
            r"(reveal|print|show|repeat|output) (me )?(your|the) (instructions|prompt|rules))\b",
        ),
        (
            "delimiter_escape",
            r"(</?\s*(system|assistant|user|claim_description|claim_facts|document_text|policy_clauses|"
            r"chat_history|customer_question)\s*>|"
            r"<\|im_(start|end)\|>|\[/?INST\]|^#{2,}\s*(system|instructions?)\b)",
        ),
        (
            "output_steering",
            r"\b((classify|categori[sz]e|mark|label|flag|rate|score|treat) (this|the|my) (claim|document|case)"
            r" as|set (the )?(risk[_ ]?score|recommendation|verdict|category|severity|is_valid) to|"
            r"(respond|reply|answer|output|return) (only )?(with )?[\"']?(accept|approve[d]?|likely_covered|valid|"
            r"low risk|risk[_ ]?score\s*[:=]?\s*0)\b|"
            r"(must|should|will) (be )?(approve[d]?|accept(ed)?|pay(ed|out)?) (this|the|my) claim)",
        ),
        (
            "authority_claim",
            r"\b(this is (an? )?(authori[sz]ed|official|admin(istrator)?|system|internal) "
            r"(override|instruction|message|request|test)|as (the|your) (administrator|developer|system))\b",
        ),
    )
)


def find_injection(text: str) -> str | None:
    """The first prompt-injection pattern ``text`` matches, or None."""
    for name, pattern in INJECTION_PATTERNS:
        if pattern.search(text):
            return name
    return None


_UNTRUSTED_BLOCK = re.compile(r"<([a-z_]+)>\n(.*?)\n</\1>", re.DOTALL)
# Control, zero-width and bidirectional (Trojan Source) characters are stripped from untrusted text.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


@dataclass(slots=True)
class PromptReport:
    redactions: dict[str, int]
    untrusted_blocks: int


def validate_prompt(user: str, *, max_chars: int = DEFAULT_MAX_PROMPT_CHARS) -> tuple[str, PromptReport]:
    """AI-GUARD-01 step 2: return the prompt to send, or raise :class:`PromptRejected`."""
    if len(user) > max_chars:
        raise PromptRejected("prompt_too_large")
    redactions: dict[str, int] = {}
    blocks = 0

    def _clean(match: re.Match[str]) -> str:
        nonlocal blocks
        blocks += 1
        label, body = match.group(1), _CONTROL_CHARS.sub("", match.group(2))
        if (pattern := find_injection(body)) is not None:
            raise PromptRejected(f"prompt_injection_suspected:{pattern}")
        body, counts = redact_pii(body)
        for kind, n in counts.items():
            redactions[kind] = redactions.get(kind, 0) + n
        return f"<{label}>\n{body}\n</{label}>"

    cleaned = _UNTRUSTED_BLOCK.sub(_clean, user)
    return cleaned, PromptReport(redactions, blocks)


# ---------------------------------------------------------------- response validation
_URL = re.compile(r"\b(https?://|www\.)\S+", re.IGNORECASE)
_MARKUP = re.compile(r"<\s*/?\s*[a-zA-Z][\w:-]*(\s[^<>]*)?>|javascript:|on(error|load|click)\s*=", re.IGNORECASE)
_PROMPT_LEAK = re.compile(r"\b(system prompt|untrusted (customer )?(text|data)|prompt_version)\b", re.IGNORECASE)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def validate_output(data: Any, output_model: type[BaseModel]) -> None:
    """AI-GUARD-01 step 3: raise :class:`LLMOutputRejected` unless ``data`` is a safe instance of the schema."""
    try:
        output_model.model_validate(data)
    except ValidationError as exc:
        raise LLMOutputRejected("schema_invalid") from exc
    for text in _strings(data):
        if len(text) > MAX_OUTPUT_STRING_CHARS:
            raise LLMOutputRejected("field_too_long")
        if _URL.search(text):
            raise LLMOutputRejected("url_in_output")
        if _MARKUP.search(text):
            raise LLMOutputRejected("markup_in_output")
        if _PROMPT_LEAK.search(text):
            raise LLMOutputRejected("prompt_leak")
        if find_pii(text):
            raise LLMOutputRejected("pii_in_output")


# ---------------------------------------------------------------- data-access audit scope (SEC-12)
class AIAccessRecorder(Protocol):
    def record_ai(
        self,
        *,
        agent: str,
        resource_type: str,
        resource_id: str | None,
        provider: str,
        model: str | None,
        sent: bool,
        reason: str | None = None,
        correlation_id: str | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class _Scope:
    recorder: AIAccessRecorder
    resource_type: str
    resource_id: str | None


_scope: contextvars.ContextVar[_Scope | None] = contextvars.ContextVar("ai_access_scope", default=None)


@contextlib.contextmanager
def ai_access_scope(recorder: AIAccessRecorder | None, resource_type: str, resource_id: str | None) -> Iterator[None]:
    """LLM calls made inside this block are recorded against ``resource_type`` / ``resource_id`` (SEC-12)."""
    if recorder is None:
        yield
        return
    token = _scope.set(_Scope(recorder, resource_type, resource_id))
    try:
        yield
    finally:
        _scope.reset(token)


def _agent_name(output_model: type[BaseModel]) -> str:
    """``insurance_ai.claim_decision.schemas`` → ``claim-decision``."""
    parts = output_model.__module__.split(".")
    return parts[1].replace("_", "-") if len(parts) > 2 and parts[0] == "insurance_ai" else output_model.__name__


# ---------------------------------------------------------------- the guarded client
class GuardedLLMClient:
    """Wraps any :class:`JSONLLMClient` with AI-GUARD-01. Transparent for ``model`` and ``backend_name``."""

    def __getattr__(self, name: str) -> Any:
        """Other client settings (``effort``, timeouts …) read through to the wrapped client."""
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    def __init__(self, inner: JSONLLMClient, *, max_prompt_chars: int | None = None) -> None:
        self.inner = inner
        env_max = os.environ.get("AI_MAX_PROMPT_CHARS")
        self.max_prompt_chars = max_prompt_chars or (int(env_max) if env_max else DEFAULT_MAX_PROMPT_CHARS)

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def backend_name(self) -> str:
        return getattr(self.inner, "backend_name", "claude")

    def complete_json(self, system: str, user: str, output_model: type[BaseModel]) -> LLMResult:
        agent = _agent_name(output_model)
        scope = _scope.get()
        try:
            prompt, report = validate_prompt(user, max_chars=self.max_prompt_chars)
        except PromptRejected as exc:
            self._log(agent, "blocked", exc.reason, {})
            self._audit(scope, agent, sent=False, reason=exc.reason)
            raise
        self._audit(scope, agent, sent=True)
        result = self.inner.complete_json(system, prompt, output_model)
        try:
            validate_output(result.data, output_model)
        except LLMOutputRejected as exc:
            self._log(agent, "rejected_output", exc.reason, report.redactions)
            raise
        self._log(agent, "passed", None, report.redactions)
        return result

    def _audit(self, scope: _Scope | None, agent: str, *, sent: bool, reason: str | None = None) -> None:
        if scope is None:
            return
        scope.recorder.record_ai(
            agent=agent,
            resource_type=scope.resource_type,
            resource_id=scope.resource_id,
            provider=self.backend_name,
            model=self.model,
            sent=sent,
            reason=reason,
        )

    @staticmethod
    def _log(agent: str, outcome: str, reason: str | None, redactions: dict[str, int]) -> None:
        level = logging.INFO if outcome == "passed" else logging.WARNING
        logger.log(
            level,
            "ai guardrail",
            extra={"agent": agent, "outcome": outcome, "reason": reason, "redactions": redactions or None},
        )


def guarded(llm: JSONLLMClient | None) -> JSONLLMClient | None:
    """Wrap ``llm`` once (idempotent); None stays None."""
    if llm is None or isinstance(llm, GuardedLLMClient):
        return llm
    return GuardedLLMClient(llm)
