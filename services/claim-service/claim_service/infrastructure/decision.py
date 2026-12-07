"""Adapter: insurance_ai Claim Decision Agent -> DecisionRecommender port (CLM-BR-31..33, 36)."""

import logging

from claim_service.domain.entities import (
    DecisionFacts,
    DecisionOutcome,
    DecisionReason,
    DecisionRecommendation,
)
from insurance_ai.base import JSONLLMClient
from insurance_ai.claim_decision import (
    ClaimDecisionAgent,
    ClaimDecisionInput,
    ClaimHistoryFacts,
    CoverageFacts,
    CustomerFacts,
    DocumentFact,
    FraudFacts,
    PolicyFacts,
)
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope

logger = logging.getLogger(__name__)
_LEVELS = {"LOW", "MEDIUM", "HIGH"}


def to_agent_input(facts: DecisionFacts) -> ClaimDecisionInput:
    """Map claim-service data to the agent schema. Nothing personal is passed (CLM-BR-31)."""
    c = facts.claim
    ai = c.classification
    fraud = None
    if c.fraud_assessed_at is not None and c.fraud_risk_score is not None:
        fraud = FraudFacts(
            risk_score=c.fraud_risk_score,
            risk_level=c.fraud_risk_level if c.fraud_risk_level in _LEVELS else "MEDIUM",  # type: ignore[arg-type]
            flags=list(c.fraud_flags),
            review_required=c.fraud_review_required,
            review_outcome="CONFIRMED_FRAUD"
            if c.fraud_confirmed
            else (c.fraud_review_outcome.value if c.fraud_review_outcome else None),  # type: ignore[arg-type]
            cleared_for_latest=c.cleared_for_latest_assessment(),
        )
    customer = facts.customer
    return ClaimDecisionInput(
        claim_amount=c.claim_amount,
        incident_date=c.incident_date,
        reported_date=c.reported_date,
        category=ai.category if ai else None,  # type: ignore[arg-type]
        severity=ai.severity if ai and ai.severity in _LEVELS else None,  # type: ignore[arg-type]
        injury_involved=c.injury_involved,
        fir_required=c.fir_required,
        fir_document_received=c.fir_document_received,
        late_reported=c.late_reported,
        description=c.description,
        customer=CustomerFacts(status=customer.status, customer_since=customer.customer_since)  # type: ignore[arg-type]
        if customer
        else None,
        policy=PolicyFacts(
            policy_type=c.policy_type,  # type: ignore[arg-type]
            start_date=c.policy_start_date,
            end_date=c.policy_end_date,
            sum_insured=c.sum_insured,
            policy_cancelled=c.policy_cancelled,
        ),
        documents=[
            DocumentFact(doc_type=d.doc_type, is_valid=d.is_valid, issues=list(d.issues))  # type: ignore[arg-type]
            for d in facts.documents
        ],
        history=ClaimHistoryFacts(
            total=facts.history.total,
            last_12_months=facts.history.last_12_months,
            rejected=facts.history.rejected,
            confirmed_fraud=facts.history.confirmed_fraud,
        ),
        fraud=fraud,
        coverage=CoverageFacts(
            verdict=facts.coverage.verdict.value,  # type: ignore[arg-type]
            exclusions_triggered=list(facts.coverage.exclusions_triggered),
        )
        if facts.coverage
        else None,
    )


class AgentDecisionRecommender:
    """LLM backend (skill.md AI-PROV-01) with the rules backend as fallback (CLM-BR-36)."""

    def __init__(
        self,
        backend: str | None = None,
        llm: JSONLLMClient | None = None,
        recorder: AIAccessRecorder | None = None,  # CLM-BR-40
    ) -> None:
        self._recorder = recorder
        self._agent = ClaimDecisionAgent(backend=backend, llm=llm)
        self._rules = self._agent if self._agent.backend == "rules" else ClaimDecisionAgent(backend="rules")

    @property
    def backend(self) -> str:
        return self._agent.backend

    def recommend(self, facts: DecisionFacts) -> DecisionOutcome:
        data = to_agent_input(facts)
        try:
            with ai_access_scope(self._recorder, "claim", facts.claim.id):
                response = self._agent.recommend(data)
            backend = response.metadata.backend
        except Exception:
            if self._agent is self._rules:
                raise
            logger.warning("LLM decision recommendation failed; using rules fallback", exc_info=True)
            response = self._rules.recommend(data)
            backend = "rules-fallback"
        out, meta = response.output, response.metadata
        return DecisionOutcome(
            recommendation=DecisionRecommendation(out.recommendation.value),
            confidence=out.confidence,
            reasons=tuple(DecisionReason(r.code.value, r.detail) for r in out.reasons),
            missing_information=tuple(m.value for m in out.missing_information),
            rationale=out.rationale,
            ai_backend=backend,
            prompt_version=meta.prompt_version,
            guard_violations=tuple(meta.guard_violations),
        )
