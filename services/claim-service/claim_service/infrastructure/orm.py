"""SQLAlchemy models — specs/database-schema.md."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.audit import AccessAuditMixin
from insurance_shared.db import OutboxEventMixin, ProcessedEventMixin, UTCDateTime

Money = Numeric(12, 2, asdecimal=True)


class Base(DeclarativeBase):
    pass


class ClaimRow(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint("status IN ('SUBMITTED','IN_REVIEW','APPROVED','REJECTED','CLOSED')", name="ck_claims_status"),
        CheckConstraint("claim_amount > 0", name="ck_claims_amount_positive"),
        Index("ix_claims_customer_created", "customer_id", "created_at"),
        Index("ix_claims_policy_incident", "policy_id", "incident_date"),
        Index("ix_claims_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    policy_id: Mapped[str] = mapped_column(String(36), nullable=False)
    policy_number: Mapped[str] = mapped_column(String(20), nullable=False)
    policy_type: Mapped[str] = mapped_column(String(16), nullable=False)
    policy_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    policy_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    sum_insured: Mapped[Decimal] = mapped_column(Money, nullable=False)
    vehicle_registration: Mapped[str] = mapped_column(String(12), nullable=False)
    incident_date: Mapped[date] = mapped_column(Date, nullable=False)
    incident_time: Mapped[str | None] = mapped_column(String(5), nullable=True)
    incident_location: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    claim_amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    approved_amount: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    fir_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    has_witness: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # v1.7 (CLM-BR-29): server default so existing databases gain it via add_missing_columns
    injury_involved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), default=False)
    reported_date: Mapped[date] = mapped_column(Date, nullable=False)
    late_reported: Mapped[bool] = mapped_column(Boolean, nullable=False)
    prior_claims_12m: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    fir_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fir_document_received: Mapped[bool] = mapped_column(Boolean, nullable=False)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    severity: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_rationale: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ai_prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ai_fir_recommended: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fraud_review_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    fraud_risk_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fraud_risk_level: Mapped[str | None] = mapped_column(String(8), nullable=True)
    fraud_flags: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    fraud_assessed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    fraud_review_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    fraud_assessment_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fraud_reviewed_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fraud_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    policy_cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    adjuster_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    settlement_reference: Mapped[str | None] = mapped_column(String(50), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    # UPDATE ... WHERE version = <loaded>; zero rows -> StaleDataError -> 409 concurrent_modification.
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class ClaimHistoryRow(Base):
    __tablename__ = "claim_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String(36), ForeignKey("claims.id"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class CoverageAssessmentRow(Base):
    """specs/database-schema.md v1.3 — separate table: re-runs never touch the claim's version column."""

    __tablename__ = "coverage_assessments"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('LIKELY_COVERED','LIKELY_NOT_COVERED','NEEDS_REVIEW')", name="ck_coverage_verdict"
        ),
    )

    claim_id: Mapped[str] = mapped_column(String(36), ForeignKey("claims.id"), primary_key=True)
    verdict: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    rationale: Mapped[str] = mapped_column(String(500), nullable=False)
    cited_clauses: Mapped[str] = mapped_column(Text, nullable=False)
    exclusions_triggered: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_clause_ids: Mapped[str] = mapped_column(Text, nullable=False)
    guard_violations: Mapped[str] = mapped_column(Text, nullable=False)
    policy_type: Mapped[str] = mapped_column(String(16), nullable=False)
    wording_version: Mapped[str] = mapped_column(String(32), nullable=False)
    ai_backend: Mapped[str] = mapped_column(String(16), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class ClaimDocumentRow(Base):
    """specs/database-schema.md v1.7 (CLM-BR-30): validation outcomes only, never document contents."""

    __tablename__ = "claim_documents"

    document_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(36), ForeignKey("claims.id"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    issues: Mapped[str] = mapped_column(Text, nullable=False)
    validated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class DecisionRecommendationRow(Base):
    """specs/database-schema.md v1.7 (CLM-BR-34). Separate table: re-runs never touch the claim version."""

    __tablename__ = "decision_recommendations"
    __table_args__ = (
        CheckConstraint("recommendation IN ('ACCEPT','REJECT','REFER')", name="ck_decision_recommendation"),
    )

    claim_id: Mapped[str] = mapped_column(String(36), ForeignKey("claims.id"), primary_key=True)
    recommendation: Mapped[str] = mapped_column(String(8), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    reasons: Mapped[str] = mapped_column(Text, nullable=False)
    missing_information: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(String(500), nullable=False)
    inputs: Mapped[str] = mapped_column(Text, nullable=False)
    ai_backend: Mapped[str] = mapped_column(String(16), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    guard_violations: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recommended_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    adjuster_decision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    adjuster_agreed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ProcessedEventRow(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class OutboxEventRow(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"


class AccessAuditRow(AccessAuditMixin, Base):
    """SEC-12 / CLM-BR-40."""
