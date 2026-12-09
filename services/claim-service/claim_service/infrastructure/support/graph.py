"""Customer Support Agent: LangGraph workflow behind the ``SupportResponder`` port (CLM-BR-42..45).

    classify_intent ──▶ rules_answer ─────────────────────────────▶ END        (rules backend)
                   └──▶ llm_answer ──▶ guard ──▶ END                          (llm backend, grounded)
                                  │          └──▶ rules_answer ──▶ END        (guard violation → rules)
                                  └──▶ rules_answer ──▶ END                   (LLM failure → rules-fallback)

The rules path is deterministic and is always the fallback (AR-11). The LLM sees only the claim facts (no personal
data) and the question as untrusted text (SEC-11); every call goes through AI-GUARD-01 and is audited (CLM-BR-45).
"""

import json
import logging
import re
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, ConfigDict, Field

from claim_service.application.dto import SupportFacts, SupportOutcome
from insurance_ai.base import JSONLLMClient, llm_backend_name, load_prompt, resolve_backend, wrap_untrusted
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope, guarded
from insurance_ai.policy_assistant.agent import promises_decision

logger = logging.getLogger(__name__)

Intent = Literal["status", "fir", "documents", "payout", "general"]
STATUSES = ("SUBMITTED", "IN_REVIEW", "APPROVED", "REJECTED", "CLOSED")
FIR_THRESHOLD = Decimal("50000")  # BR-02: the one number the answer may state that is not a claim fact
MAX_ANSWER_CHARS = 600


class CustomerSupportAnswer(BaseModel):
    """LLM output schema (AI-PROV-01 strict JSON; AI-GUARD-01 validates it)."""

    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    intent: Intent


class SupportState(TypedDict, total=False):
    claim_id: str
    question: str
    facts: SupportFacts
    intent: Intent
    answer: str
    backend: str
    llm_failed: bool
    guard_violations: list[str]


# ---------------------------------------------------------------------------- rules (deterministic)
_INTENT_PATTERNS: tuple[tuple[Intent, re.Pattern[str]], ...] = (
    ("status", re.compile(r"\b(status|progress|where|track|update)\b")),
    ("fir", re.compile(r"\b(fir|police|report)\b")),
    ("documents", re.compile(r"\b(document|documents|upload|missing)\b")),
    ("payout", re.compile(r"\b(payout|settlement|approved|amount)\b")),
)


def classify_intent(question: str) -> Intent:
    lowered = question.lower()
    return next((intent for intent, pattern in _INTENT_PATTERNS if pattern.search(lowered)), "general")


def rules_answer(intent: Intent, facts: SupportFacts) -> str:
    number, status = facts.claim_number, facts.status
    if intent == "status":
        return f"Claim {number} is currently {status}."
    if intent == "fir":
        if facts.fir_document_received:
            return f"The FIR document for claim {number} has been received."
        if facts.fir_required:
            return f"Claim {number} requires an FIR document before approval."
        return f"Claim {number} does not require an FIR based on its current amount."
    if intent == "documents":
        fir_text = (
            "the FIR document is received" if facts.fir_document_received else "the FIR document is still pending"
        )
        return f"Claim {number} is {status}; {fir_text}."
    if intent == "payout":
        if status == "APPROVED":
            amount = f" for INR {facts.approved_amount}" if facts.approved_amount else ""
            return f"Claim {number} is approved{amount}."
        if status == "REJECTED":
            return f"Claim {number} was rejected."
        if status == "CLOSED":
            ref = f" with settlement reference {facts.settlement_reference}" if facts.settlement_reference else ""
            return f"Claim {number} is closed{ref}."
        return f"Claim {number} is {status}, so no final payout information is available yet."
    return (
        f"Claim {number} is {status}. I can provide status, FIR/document, "
        "approval, or settlement information for this claim."
    )


# ---------------------------------------------------------------------------- grounding guard (CLM-BR-44)
_STATUS_TOKEN = re.compile(r"\b(" + "|".join(STATUSES) + r"|IN REVIEW)\b")
_STATUS_CLAIM = re.compile(r"\b(?:is|has been|was|now)\s+(approved|rejected|closed|settled)\b", re.IGNORECASE)
_STATUS_WORD = {"approved": "APPROVED", "rejected": "REJECTED", "closed": "CLOSED", "settled": "CLOSED"}
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _value(token: str) -> Decimal | None:
    try:
        return Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None


def _allowed_numbers(facts: SupportFacts) -> tuple[set[str], set[Decimal]]:
    fact_text = " ".join(str(v) for v in asdict(facts).values() if v is not None)
    tokens = set(_NUMBER.findall(fact_text))
    values = {v for t in tokens if (v := _value(t)) is not None} | {FIR_THRESHOLD}
    return tokens, values


def guard_violations(answer: str, facts: SupportFacts) -> list[str]:
    """CLM-BR-44: reasons the LLM answer may not be shown; empty when it is grounded in the facts."""
    violations: list[str] = []
    stated = {m.replace(" ", "_") for m in _STATUS_TOKEN.findall(answer)}
    stated |= {_STATUS_WORD[m.lower()] for m in _STATUS_CLAIM.findall(answer)}
    if stated - {facts.status}:
        violations.append("status_mismatch")
    tokens, values = _allowed_numbers(facts)
    unsupported = [n for n in _NUMBER.findall(answer) if n not in tokens and _value(n.rstrip(",")) not in values]
    if unsupported:
        violations.append(f"unsupported_number:{len(unsupported)}")
    if promises_decision(answer):
        violations.append("decision_promise")
    return violations


# ---------------------------------------------------------------------------- the graph
class LangGraphSupportResponder:
    """``SupportResponder`` adapter. ``backend``: rules | llm | claude (None → ``AI_BACKEND``)."""

    def __init__(
        self,
        backend: str | None = None,
        llm: JSONLLMClient | None = None,
        recorder: AIAccessRecorder | None = None,  # CLM-BR-45 / CLM-BR-40
    ) -> None:
        self.backend = resolve_backend(backend)
        if self.backend == "claude" and llm is None:
            raise ValueError("the llm support backend needs an LLM client")
        self._llm = guarded(llm) if self.backend == "claude" else None  # AI-GUARD-01
        self._recorder = recorder
        self.prompt = load_prompt(Path(__file__).parent)
        self._graph = self._build()

    @property
    def model(self) -> str | None:
        return getattr(self._llm, "model", None)

    def answer(self, *, claim_id: str, question: str, facts: SupportFacts) -> SupportOutcome:
        state = self._graph.invoke({"claim_id": claim_id, "question": question, "facts": facts, "guard_violations": []})
        return SupportOutcome(
            answer=state["answer"],
            intent=state["intent"],
            ai_backend=state["backend"],
            guard_violations=tuple(state.get("guard_violations", [])),
        )

    def _build(self):  # type: ignore[no-untyped-def]
        graph = StateGraph(SupportState)
        graph.add_node("classify_intent", self._classify_node)
        graph.add_node("rules_answer", self._rules_node)
        graph.add_node("llm_answer", self._llm_node)
        graph.add_node("guard", self._guard_node)
        graph.set_entry_point("classify_intent")
        graph.add_conditional_edges(
            "classify_intent",
            lambda _: "llm_answer" if self._llm is not None else "rules_answer",
            ["llm_answer", "rules_answer"],
        )
        graph.add_conditional_edges(
            "llm_answer", lambda s: "rules_answer" if s.get("llm_failed") else "guard", ["guard", "rules_answer"]
        )
        graph.add_conditional_edges(
            "guard", lambda s: "rules_answer" if s.get("guard_violations") else END, ["rules_answer", END]
        )
        graph.add_edge("rules_answer", END)
        return graph.compile()

    # -- nodes
    @staticmethod
    def _classify_node(state: SupportState) -> dict:
        return {"intent": classify_intent(state["question"])}

    @staticmethod
    def _rules_node(state: SupportState) -> dict:
        # The rules answer always uses the deterministic intent, never the LLM's.
        intent = classify_intent(state["question"])
        backend = "rules-fallback" if state.get("llm_failed") else "rules"
        return {"intent": intent, "answer": rules_answer(intent, state["facts"]), "backend": backend}

    def _llm_node(self, state: SupportState) -> dict:
        assert self._llm is not None
        user = self.prompt.user_template.format(
            facts_json=json.dumps(asdict(state["facts"]), sort_keys=True),
            intent=state["intent"],
            question_block=wrap_untrusted("customer_question", state["question"]),
        )
        try:
            with ai_access_scope(self._recorder, "claim", state["claim_id"]):
                result = self._llm.complete_json(self.prompt.system, user, CustomerSupportAnswer)
            output = CustomerSupportAnswer.model_validate(result.data)
        except Exception:  # CLM-BR-45: timeout, network, refusal, AI-GUARD-01 rejection
            logger.warning("support LLM answer failed; using rules fallback", exc_info=True)
            return {"llm_failed": True}
        return {
            "answer": output.answer.strip(),
            "intent": output.intent,
            "backend": llm_backend_name(self._llm, self.backend),
        }

    @staticmethod
    def _guard_node(state: SupportState) -> dict:
        violations = guard_violations(state["answer"], state["facts"])
        if violations:
            logger.warning("support LLM answer failed the grounding guard", extra={"violations": violations})
        return {"guard_violations": violations}
