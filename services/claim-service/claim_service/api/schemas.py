"""Request/response models — specs/api-spec.md."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

from claim_service.domain.entities import Claim, CoverageAssessment, DecisionRecord, HistoryEntry

MoneyOut = Annotated[Decimal, PlainSerializer(lambda v: f"{v:.2f}", return_type=str)]
PolicyId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,36}$")]  # CLM-BR-20
FirNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=50, pattern=r"^[A-Za-z0-9/-]+$")
]
IncidentTime = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
StatusName = Literal["SUBMITTED", "IN_REVIEW", "APPROVED", "REJECTED", "CLOSED"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubmitClaimRequest(_Request):
    policy_id: PolicyId
    incident_date: date
    incident_time: IncidentTime | None = None
    incident_location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=5000)]
    claim_amount: Decimal = Field(gt=0, le=Decimal("10000000.00"), decimal_places=2)
    fir_number: FirNumber | None = None
    has_witness: bool = False
    injury_involved: bool = False  # CLM-BR-29


class TransitionRequest(_Request):
    to_status: Literal["IN_REVIEW", "APPROVED", "REJECTED", "CLOSED"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    approved_amount: Decimal | None = Field(default=None, decimal_places=2)
    settlement_reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)] | None = None


class StaffView(BaseModel):
    """Staff-only fields (CLM-BR-14) — never returned to customers."""

    fraud_review_required: bool
    fraud_risk_score: int | None
    fraud_risk_level: str | None
    fraud_flags: list[str]
    fraud_assessed_at: datetime | None
    fraud_review_outcome: str | None
    fraud_assessment_version: int | None
    fraud_reviewed_version: int | None
    ai_confidence: float | None
    ai_rationale: str | None
    ai_prompt_version: str | None
    ai_fir_recommended: bool | None
    late_reported: bool
    prior_claims_12m: int
    policy_cancelled: bool
    adjuster_id: str | None
    sum_insured: MoneyOut

    @classmethod
    def of(cls, c: Claim) -> "StaffView":
        ai = c.classification
        return cls(
            fraud_review_required=c.fraud_review_required,
            fraud_risk_score=c.fraud_risk_score,
            fraud_risk_level=c.fraud_risk_level,
            fraud_flags=c.fraud_flags,
            fraud_assessed_at=c.fraud_assessed_at,
            fraud_review_outcome=c.fraud_review_outcome.value if c.fraud_review_outcome else None,
            fraud_assessment_version=c.fraud_assessment_version,
            fraud_reviewed_version=c.fraud_reviewed_version,
            ai_confidence=ai.confidence if ai else None,
            ai_rationale=ai.rationale if ai else None,
            ai_prompt_version=ai.prompt_version if ai else None,
            ai_fir_recommended=ai.fir_recommended if ai else None,
            late_reported=c.late_reported,
            prior_claims_12m=c.prior_claims_12m,
            policy_cancelled=c.policy_cancelled,
            adjuster_id=c.adjuster_id,
            sum_insured=c.sum_insured,
        )


class ClaimResponse(BaseModel):
    id: str
    claim_number: str
    policy_id: str
    policy_number: str
    customer_id: str
    status: StatusName
    incident_date: date
    incident_time: str | None
    incident_location: str
    description: str
    claim_amount: MoneyOut
    approved_amount: MoneyOut | None
    fir_number: str | None
    fir_required: bool
    fir_document_received: bool
    injury_involved: bool
    category: str | None
    severity: str | None
    rejection_reason: str | None
    settlement_reference: str | None
    submitted_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    staff_view: StaffView | None

    @classmethod
    def of(cls, c: Claim, *, staff: bool) -> "ClaimResponse":
        return cls(
            id=c.id,
            claim_number=c.claim_number,
            policy_id=c.policy_id,
            policy_number=c.policy_number,
            customer_id=c.customer_id,
            status=c.status.value,
            incident_date=c.incident_date,
            incident_time=c.incident_time,
            incident_location=c.incident_location,
            description=c.description,
            claim_amount=c.claim_amount,
            approved_amount=c.approved_amount,
            fir_number=c.fir_number,
            fir_required=c.fir_required,
            fir_document_received=c.fir_document_received,
            injury_involved=c.injury_involved,
            category=c.classification.category if c.classification else None,
            severity=c.classification.severity if c.classification else None,
            rejection_reason=c.rejection_reason,
            settlement_reference=c.settlement_reference,
            submitted_at=c.created_at,
            updated_at=c.updated_at,
            closed_at=c.closed_at,
            staff_view=StaffView.of(c) if staff else None,
        )


class ClaimPage(BaseModel):
    items: list[ClaimResponse]
    total: int
    limit: int
    offset: int


class SupportChatRequest(_Request):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    claim_id: PolicyId | None = None


class SupportChatResponse(BaseModel):
    answered: bool
    answer: str
    claim_id: str | None = None
    status: StatusName | None = None
    ai_backend: str | None = None  # CLM-BR-44: rules | rules-fallback | LLM provider


class HistoryEntryResponse(BaseModel):
    from_status: str | None
    to_status: str
    actor_id: str
    reason: str | None
    occurred_at: datetime

    @classmethod
    def of(cls, h: HistoryEntry) -> "HistoryEntryResponse":
        return cls(
            from_status=h.from_status.value if h.from_status else None,
            to_status=h.to_status.value,
            actor_id=h.actor_id,
            reason=h.reason,
            occurred_at=h.occurred_at,
        )


class CitedClauseResponse(BaseModel):
    clause_id: str
    section: Literal["COVER", "EXCLUSION", "CONDITION", "DEDUCTIBLE"]
    title: str
    excerpt: str


class CoverageResponse(BaseModel):
    """Staff-only advisory coverage check (FR-CLM-07, CLM-BR-25)."""

    claim_id: str
    verdict: Literal["LIKELY_COVERED", "LIKELY_NOT_COVERED", "NEEDS_REVIEW"]
    confidence: float
    rationale: str
    cited_clauses: list[CitedClauseResponse]
    exclusions_triggered: list[str]
    evidence: list[str]
    policy_type: str
    wording_version: str
    retrieved_clause_ids: list[str]
    ai_backend: str
    prompt_version: str
    guard_violations: list[str]
    assessed_at: datetime

    @classmethod
    def of(cls, a: CoverageAssessment) -> "CoverageResponse":
        return cls(
            claim_id=a.claim_id,
            verdict=a.verdict.value,
            confidence=a.confidence,
            rationale=a.rationale,
            cited_clauses=[
                CitedClauseResponse(clause_id=c.clause_id, section=c.section, title=c.title, excerpt=c.excerpt)  # type: ignore[arg-type]
                for c in a.cited_clauses
            ],
            exclusions_triggered=list(a.exclusions_triggered),
            evidence=list(a.evidence),
            policy_type=a.policy_type,
            wording_version=a.wording_version,
            retrieved_clause_ids=list(a.retrieved_clause_ids),
            ai_backend=a.ai_backend,
            prompt_version=a.prompt_version,
            guard_violations=list(a.guard_violations),
            assessed_at=a.assessed_at,
        )


class DecisionReasonResponse(BaseModel):
    code: str
    detail: str


class DecisionRecommendationResponse(BaseModel):
    """Staff-only advisory recommendation (FR-CLM-08, CLM-BR-34/35)."""

    claim_id: str
    recommendation: Literal["ACCEPT", "REJECT", "REFER"]
    confidence: float
    reasons: list[DecisionReasonResponse]
    missing_information: list[str]
    rationale: str
    inputs: dict
    ai_backend: str
    prompt_version: str
    guard_violations: list[str]
    requested_by: str
    recommended_at: datetime
    adjuster_decision: Literal["APPROVED", "REJECTED"] | None
    adjuster_agreed: bool | None

    @classmethod
    def of(cls, r: DecisionRecord) -> "DecisionRecommendationResponse":
        o = r.outcome
        return cls(
            claim_id=r.claim_id,
            recommendation=o.recommendation.value,
            confidence=o.confidence,
            reasons=[DecisionReasonResponse(code=x.code, detail=x.detail) for x in o.reasons],
            missing_information=list(o.missing_information),
            rationale=o.rationale,
            inputs=r.inputs,
            ai_backend=o.ai_backend,
            prompt_version=o.prompt_version,
            guard_violations=list(o.guard_violations),
            requested_by=r.requested_by,
            recommended_at=r.recommended_at,
            adjuster_decision=r.adjuster_decision,  # type: ignore[arg-type]
            adjuster_agreed=r.adjuster_agreed,
        )


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


class AvailableCoverResponse(BaseModel):
    """CLM-BR-39."""

    policy_id: str
    sum_insured: MoneyOut
    approved_amount: MoneyOut
    pending_amount: MoneyOut
    available_cover: MoneyOut
    term_start: date
    term_end: date


class HealthResponse(BaseModel):
    status: str
    service: str | None = None
