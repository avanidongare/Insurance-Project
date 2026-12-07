"""Adapter: insurance_ai Policy Assistant Agent -> PolicyAssistant port (POL-BR-32…34)."""

import logging

from insurance_ai.base import JSONLLMClient
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope
from insurance_ai.policy_assistant import ChatTurn as AgentTurn
from insurance_ai.policy_assistant import PolicyAssistantAgent, PolicyAssistantInput, RetrievedClause
from policy_service.domain.assistant import AssistantDraft, ChatTurn
from policy_service.domain.wording import ClausePassage

logger = logging.getLogger(__name__)
MAX_CLAUSES = 8


def to_retrieved_clause(passage: ClausePassage) -> RetrievedClause:
    c = passage.clause
    return RetrievedClause(
        clause_id=c.clause_id,
        section=c.section.value,
        title=c.title,
        text=c.text,
        categories=list(c.categories),
        triggers=list(c.triggers),
        excludes_categories=list(c.excludes_categories),
        score=passage.score,
    )


class AgentPolicyAssistant:
    """LLM backend (AI-PROV-01) with the deterministic rules agent as fallback (POL-BR-33)."""

    def __init__(
        self,
        backend: str | None = None,
        llm: JSONLLMClient | None = None,
        recorder: AIAccessRecorder | None = None,  # POL-BR-34: ai_input audit rows
    ) -> None:
        self._recorder = recorder
        self._agent = PolicyAssistantAgent(backend=backend, llm=llm)
        self._rules = self._agent if self._agent.backend == "rules" else PolicyAssistantAgent(backend="rules")

    @property
    def backend(self) -> str:
        return self._agent.backend

    @property
    def model(self) -> str | None:
        return self._agent.model

    def answer(
        self,
        *,
        question: str,
        history: tuple[ChatTurn, ...],
        policy_type: str,
        passages: tuple[ClausePassage, ...],
        audit_resource: tuple[str, str | None],
    ) -> AssistantDraft:
        data = PolicyAssistantInput(
            question=question,
            policy_type=policy_type,
            clauses=[to_retrieved_clause(p) for p in passages[:MAX_CLAUSES]],
            history=[AgentTurn(role=t.role.value, content=t.content) for t in history],
        )
        try:
            with ai_access_scope(self._recorder, *audit_resource):
                response = self._agent.answer(data)
        except Exception:
            if self._agent is self._rules:
                raise
            logger.warning("LLM policy assistant failed; using rules fallback", exc_info=True)
            response = self._rules.answer(data)
        out, meta = response.output, response.metadata
        return AssistantDraft(
            answer=out.answer,
            answered=out.answered,
            cited_clause_ids=tuple(out.cited_clauses),
            ai_backend=meta.backend,
            prompt_version=meta.prompt_version,
            model=meta.model,
            input_tokens=meta.input_tokens,
            output_tokens=meta.output_tokens,
            cost_usd=meta.cost_usd,
            latency_ms=meta.latency_ms,
            guard_violations=tuple(meta.guard_violations),
        )
