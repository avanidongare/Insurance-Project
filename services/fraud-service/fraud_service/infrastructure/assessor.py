"""Adapter: insurance_ai Fraud Detection Agent -> FraudAssessor port, with rules fallback (FRD-BR-03/04)."""

import logging
from collections.abc import Callable
from decimal import Decimal

from fraud_service.domain.entities import AssessmentResult, ClaimFacts, Flag
from insurance_ai.fraud_detection import FraudAssessmentInput, FraudDetectionAgent, FraudThresholds
from insurance_ai.guardrails import AIAccessRecorder, ai_access_scope

logger = logging.getLogger(__name__)
AgentFactory = Callable[[str, FraudThresholds], FraudDetectionAgent]


def _default_factory(backend: str, thresholds: FraudThresholds) -> FraudDetectionAgent:
    return FraudDetectionAgent(backend=backend, thresholds=thresholds)


class AgentFraudAssessor:
    def __init__(
        self,
        backend: str,
        amount_threshold: Decimal,
        risk_score_threshold: int,
        agent_factory: AgentFactory = _default_factory,
        recorder: AIAccessRecorder | None = None,  # FRD-BR-14: ai_input audit rows
    ) -> None:
        self._recorder = recorder
        self._thresholds = FraudThresholds(amount_threshold, risk_score_threshold)  # config only (BR-04)
        self._factory = agent_factory
        self._primary_backend = backend
        self._primary: FraudDetectionAgent | None = None
        self._rules = agent_factory("rules", self._thresholds)

    def _primary_agent(self) -> FraudDetectionAgent:
        if self._primary is None:
            self._primary = (
                self._rules
                if self._primary_backend == "rules"
                else self._factory(self._primary_backend, self._thresholds)
            )
        return self._primary

    def assess(self, facts: ClaimFacts, *, duplicate_document: bool) -> AssessmentResult:
        data = FraudAssessmentInput(
            claim_id=facts.claim_id,
            claim_amount=facts.amount,
            sum_insured=facts.sum_insured,
            policy_start_date=facts.policy_start_date,
            incident_date=facts.incident_date,
            reported_date=facts.reported_date,
            incident_time=facts.incident_time,
            prior_claims_12m=facts.prior_claims_12m,
            fir_number=facts.fir_number,
            has_witness=facts.has_witness,
            duplicate_document=duplicate_document,
            description=facts.description,
            declared_category=facts.category,  # None -> consistency check skipped (FRD-BR-02)
        )
        try:
            with ai_access_scope(self._recorder, "claim", facts.claim_id):
                response = self._primary_agent().assess(data)
            backend_label = response.metadata.backend  # provider that answered, e.g. azure_openai
        except Exception:
            if self._primary_backend == "rules":
                raise  # nothing safer to fall back to: let the consumer retry / dead-letter
            logger.warning("primary fraud backend failed; using rules fallback", exc_info=True)
            response = self._rules.assess(data)
            backend_label = "rules-fallback"
        out, meta = response.output, response.metadata
        return AssessmentResult(
            risk_score=out.risk_score,
            risk_level=out.risk_level.value,
            flags=[Flag(f.code.value, f.weight, f.reason) for f in out.flags],
            requires_manual_review=out.requires_manual_review,
            rationale=out.rationale,
            backend=backend_label,
            prompt_version=meta.prompt_version,
            latency_ms=meta.latency_ms,
            cost_usd=meta.cost_usd,
            guard_violations=list(meta.guard_violations),
        )
