"""Fraud Detection Agent — see agent.md."""

import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from insurance_ai.base import (
    AgentResponse,
    JSONLLMClient,
    ResponseMetadata,
    cost_usd,
    default_llm_client,
    llm_backend_name,
    load_prompt,
    resolve_backend,
    timed,
    wrap_untrusted,
)
from insurance_ai.claim_classification.agent import ClaimClassificationAgent
from insurance_ai.claim_classification.schemas import ClaimCategory, ClaimClassificationInput
from insurance_ai.fraud_detection.schemas import (
    FLAG_WEIGHTS,
    FraudAssessment,
    FraudAssessmentInput,
    FraudFlag,
    FraudFlagCode,
    FraudThresholds,
    RiskLevel,
)

COMPONENT = "fraud_detection"
_DIR = Path(__file__).parent
FIR_AMOUNT_THRESHOLD = Decimal("50000.00")


def risk_level_for(score: int) -> RiskLevel:
    if score >= 70:
        return RiskLevel.HIGH
    return RiskLevel.MEDIUM if score >= 40 else RiskLevel.LOW


def _narrative_category(data: FraudAssessmentInput) -> ClaimCategory:
    classifier = ClaimClassificationAgent(backend="rules")
    return classifier.classify(
        ClaimClassificationInput(description=data.description, claim_amount=Decimal("0.00"))
    ).output.category


def _is_night(time_str: str | None) -> bool:
    if not time_str:
        return False
    hour = int(time_str.split(":")[0])
    return hour >= 23 or hour < 5


# FRD-BR-13: the only flag the LLM decides; every other flag is a fact computed in code.
JUDGEMENT_FLAGS = frozenset({FraudFlagCode.INCONSISTENT_DESCRIPTION})


def flag_conditions(data: FraudAssessmentInput, t: FraudThresholds) -> dict[FraudFlagCode, Callable[[], str | None]]:
    """Deterministic precondition per flag. Returns the reason string when the flag applies, else None.

    Shared by the rule backend (to raise flags) and the hallucination guard (to verify LLM flags).
    """
    days_since_start = (data.incident_date - data.policy_start_date).days
    report_delay = (data.reported_date - data.incident_date).days
    ratio = data.claim_amount / data.sum_insured

    def early() -> str | None:
        return f"incident {days_since_start} days after policy start" if 0 <= days_since_start <= 30 else None

    def ratio_flag() -> str | None:
        return f"claim is {ratio:.0%} of sum insured" if ratio >= Decimal("0.8") else None

    def late() -> str | None:
        return f"reported {report_delay} days after incident" if report_delay > 30 else None

    def frequent() -> str | None:
        return f"{data.prior_claims_12m} claims in last 12 months" if data.prior_claims_12m >= 3 else None

    def missing_fir() -> str | None:
        return (
            "amount above 50000 without FIR number"
            if (data.claim_amount > FIR_AMOUNT_THRESHOLD and not data.fir_number)
            else None
        )

    def duplicate() -> str | None:
        return "document checksum seen on another claim" if data.duplicate_document else None

    def night() -> str | None:
        return (
            f"incident at {data.incident_time} with no witness or FIR"
            if (_is_night(data.incident_time) and not data.has_witness and not data.fir_number)
            else None
        )

    def inconsistent() -> str | None:
        if data.declared_category is None:
            return None  # no declared category is not evidence of inconsistency (FRD-BR-02)
        narrative = _narrative_category(data)
        if narrative is not ClaimCategory.OTHER and narrative.value != data.declared_category:
            return f"narrative suggests {narrative.value}, declared {data.declared_category}"
        return None

    def above_threshold() -> str | None:
        return f"amount above review threshold {t.amount_threshold}" if data.claim_amount > t.amount_threshold else None

    return {
        FraudFlagCode.EARLY_CLAIM: early,
        FraudFlagCode.HIGH_AMOUNT_RATIO: ratio_flag,
        FraudFlagCode.LATE_REPORTING: late,
        FraudFlagCode.FREQUENT_CLAIMS: frequent,
        FraudFlagCode.MISSING_FIR: missing_fir,
        FraudFlagCode.DUPLICATE_DOCUMENT: duplicate,
        FraudFlagCode.NIGHT_INCIDENT_NO_WITNESS: night,
        FraudFlagCode.INCONSISTENT_DESCRIPTION: inconsistent,
        FraudFlagCode.ABOVE_REVIEW_THRESHOLD: above_threshold,
    }


def requires_review(amount: Decimal, score: int, t: FraudThresholds) -> bool:
    """BR-04."""
    return amount > t.amount_threshold or score >= t.risk_score_threshold


class FraudDetectionAgent:
    def __init__(
        self,
        backend: str | None = None,
        thresholds: FraudThresholds | None = None,
        llm: JSONLLMClient | None = None,
    ) -> None:
        self.backend = resolve_backend(backend)
        self.thresholds = thresholds or FraudThresholds.from_env()
        self.prompt = load_prompt(_DIR)
        self._llm = llm
        if self.backend == "claude" and self._llm is None:
            self._llm = default_llm_client()  # AI_PROVIDER / AI_MODEL (skill.md AI-PROV-01)

    def assess(self, data: FraudAssessmentInput) -> AgentResponse[FraudAssessment]:
        meta = ResponseMetadata(COMPONENT, llm_backend_name(self._llm, self.backend), self.prompt.version)
        if self.backend == "rules":
            output, meta.latency_ms = timed(lambda: self._assess_rules(data))
        else:
            output, meta.latency_ms = timed(lambda: self._assess_llm(data, meta))
        return AgentResponse(output, meta)

    def _finalise(self, data: FraudAssessmentInput, flags: list[FraudFlag], rationale: str) -> FraudAssessment:
        score = min(100, sum(f.weight for f in flags))
        return FraudAssessment(
            claim_id=data.claim_id,
            risk_score=score,
            risk_level=risk_level_for(score),
            flags=flags,
            requires_manual_review=requires_review(data.claim_amount, score, self.thresholds),
            rationale=rationale,
        )

    def _assess_rules(self, data: FraudAssessmentInput) -> FraudAssessment:
        flags = []
        for code, condition in flag_conditions(data, self.thresholds).items():
            reason = condition()
            if reason:
                flags.append(FraudFlag(code=code, weight=FLAG_WEIGHTS[code], reason=reason))
        scored = [f.code.value for f in flags if f.weight]
        rationale = f"Risk indicators: {', '.join(scored)}." if scored else "No fraud indicators found."
        return self._finalise(data, flags, rationale)

    def _assess_llm(self, data: FraudAssessmentInput, meta: ResponseMetadata) -> FraudAssessment:
        assert self._llm is not None
        facts = data.model_dump(mode="json", exclude={"description"})
        user = self.prompt.user_template.format(
            facts_json=json.dumps(facts, indent=2),
            amount_threshold=f"{self.thresholds.amount_threshold:.2f}",
            description_block=wrap_untrusted("claim_description", data.description),
        )
        result = self._llm.complete_json(self.prompt.system, user, FraudAssessment)
        meta.model, meta.input_tokens, meta.output_tokens = result.model, result.input_tokens, result.output_tokens
        meta.cost_usd = cost_usd(result.model, result.input_tokens, result.output_tokens)
        raw = FraudAssessment.model_validate(result.data)

        # Hallucination guard: keep only catalogue flags whose deterministic precondition holds.
        conditions = flag_conditions(data, self.thresholds)
        grounded = []
        for flag in raw.flags:
            if conditions[flag.code]() is None:
                meta.guard_violations.append(f"ungrounded_flag:{flag.code.value}")
                continue
            grounded.append(FraudFlag(code=flag.code, weight=FLAG_WEIGHTS[flag.code], reason=flag.reason))
        # FRD-BR-13: factual flags never depend on the model - restore any it left out.
        listed = {f.code for f in grounded}
        for code, condition in conditions.items():
            if code in JUDGEMENT_FLAGS or code in listed:
                continue
            reason = condition()
            if reason:
                meta.guard_violations.append(f"omitted_flag:{code.value}")
                grounded.append(FraudFlag(code=code, weight=FLAG_WEIGHTS[code], reason=reason))
        return self._finalise(data, grounded, raw.rationale)
