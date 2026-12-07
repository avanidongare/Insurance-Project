"""Adapter: insurance_ai Claim Classification Agent -> ClaimClassifier port (CLM-BR-13)."""

import logging
from decimal import Decimal

from claim_service.domain.entities import Classification
from insurance_ai.base import JSONLLMClient
from insurance_ai.claim_classification import ClaimClassificationAgent, ClaimClassificationInput
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope

logger = logging.getLogger(__name__)


class AgentClaimClassifier:
    """LLM backend (skill.md AI-PROV-01) with the rules classifier as fallback (CLM-BR-13)."""

    def __init__(
        self,
        backend: str | None = None,
        llm: JSONLLMClient | None = None,
        recorder: AIAccessRecorder | None = None,  # CLM-BR-40: ai_input audit rows
    ) -> None:
        self._recorder = recorder
        self._agent = ClaimClassificationAgent(backend=backend, llm=llm)  # AI_BACKEND env when None (rules default)
        self._rules = self._agent if self._agent.backend == "rules" else ClaimClassificationAgent(backend="rules")

    def classify(
        self,
        *,
        description: str,
        amount: Decimal,
        policy_type: str,
        fir_number: str | None,
        claim_id: str | None = None,
    ) -> Classification:
        data = ClaimClassificationInput(
            description=description, claim_amount=amount, policy_type=policy_type, fir_number=fir_number
        )
        try:
            with ai_access_scope(self._recorder, "claim", claim_id):
                response = self._agent.classify(data)
        except Exception:
            if self._agent is self._rules:
                raise
            logger.warning("LLM claim classification failed; using rules fallback", exc_info=True)
            response = self._rules.classify(data)
        out = response.output
        return Classification(
            category=out.category.value,
            severity=out.severity.value,
            confidence=out.confidence,
            rationale=out.rationale,
            prompt_version=response.metadata.prompt_version,
            fir_recommended=out.fir_required,
        )
