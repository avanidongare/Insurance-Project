"""Use case: the policy assistant chatbot — retrieve wording clauses, generate a cited answer (POL-BR-30…35)."""

import logging
from dataclasses import dataclass

from insurance_shared.errors import Forbidden, ValidationFailed
from insurance_shared.security.principal import Principal, Role
from policy_service.application.ports import PolicyAssistant, WordingIndex
from policy_service.application.services import PolicyApplicationService
from policy_service.domain.assistant import AssistantReply, ChatTurn, Citation, excerpt, retrieval_query
from policy_service.domain.errors import AssistantDisabled

logger = logging.getLogger(__name__)
ASSISTANT_ROLES = (Role.CUSTOMER, Role.ADJUSTER, Role.ADMIN)


@dataclass(frozen=True, slots=True)
class AskCommand:
    question: str
    policy_id: str | None = None
    policy_type: str | None = None
    history: tuple[ChatTurn, ...] = ()


class PolicyAssistantService:
    def __init__(
        self,
        index: WordingIndex,
        assistant: PolicyAssistant | None,  # None = ASSISTANT_ENABLED=false (POL-BR-35)
        policies: PolicyApplicationService,
        *,
        top_k: int = 4,
    ) -> None:
        self._index = index
        self._assistant = assistant
        self._policies = policies
        self._top_k = top_k

    def ask(self, principal: Principal, cmd: AskCommand) -> AssistantReply:
        if self._assistant is None:
            raise AssistantDisabled()
        if principal.role not in ASSISTANT_ROLES:  # AR-13: re-checked here, not only at the route
            raise Forbidden("The policy assistant is for customers and staff.")
        policy_type = self._scope(principal, cmd)
        result = self._index.search(policy_type, retrieval_query(cmd.question, cmd.history), None, self._top_k)
        draft = self._assistant.answer(
            question=cmd.question,
            history=cmd.history,
            policy_type=policy_type,
            passages=result.passages,
            audit_resource=("policy", cmd.policy_id) if cmd.policy_id else ("policy_type", policy_type),
        )
        by_id = {p.clause.clause_id: p.clause for p in result.passages}
        citations = tuple(  # POL-BR-33: only retrieved clauses can be cited (belt and braces after the agent)
            Citation(cid, by_id[cid].section.value, by_id[cid].title, excerpt(by_id[cid].text))
            for cid in dict.fromkeys(draft.cited_clause_ids)
            if cid in by_id
        )
        answered = draft.answered and bool(citations)
        # POL-BR-34: never the question or history text.
        logger.info(
            "policy assistant answered",
            extra={
                "policy_type": policy_type,
                "scope": "policy" if cmd.policy_id else "policy_type",
                "history_turns": len(cmd.history),
                "hits": len(result.passages),
                "answered": answered,
                "citations": len(citations),
                "ai_backend": draft.ai_backend,
                "model": draft.model,
                "input_tokens": draft.input_tokens,
                "output_tokens": draft.output_tokens,
                "cost_usd": draft.cost_usd,
                "latency_ms": draft.latency_ms,
                "guard_violations": list(draft.guard_violations),
                "wording_version": result.wording_version,
            },
        )
        return AssistantReply(
            answer=draft.answer,
            answered=answered,
            citations=citations if answered else (),
            policy_type=policy_type,
            policy_id=cmd.policy_id,
            wording_version=result.wording_version,
            ai_backend=draft.ai_backend,
            prompt_version=draft.prompt_version,
        )

    def _scope(self, principal: Principal, cmd: AskCommand) -> str:
        """POL-BR-30: exactly one of policy_id / policy_type; a policy is read under the normal rules (POL-BR-15)."""
        if (cmd.policy_id is None) == (cmd.policy_type is None):
            raise ValidationFailed("Give either policy_id or policy_type, not both.")
        if cmd.policy_id is not None:
            return str(self._policies.get_policy(principal, cmd.policy_id).policy_type)
        return str(cmd.policy_type)
