"""SQLAlchemy models — specs/database-schema.md."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.audit import AccessAuditMixin
from insurance_shared.db import OutboxEventMixin, ProcessedEventMixin, UTCDateTime


class Base(DeclarativeBase):
    pass


class AssessmentRow(Base):
    __tablename__ = "assessments"
    __table_args__ = (
        CheckConstraint("review_status IN ('NOT_REQUIRED','PENDING','COMPLETED')", name="ck_assessments_review"),
        CheckConstraint("risk_score BETWEEN 0 AND 100", name="ck_assessments_score"),
        Index("ix_assessments_queue", "review_status", "risk_score"),
    )

    claim_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    facts: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_version: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(8), nullable=False)
    flags: Mapped[str] = mapped_column(Text, nullable=False)
    requires_manual_review: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rationale: Mapped[str] = mapped_column(String(600), nullable=False)
    backend: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    duplicate_document: Mapped[bool] = mapped_column(Boolean, nullable=False)
    review_status: Mapped[str] = mapped_column(String(16), nullable=False)
    review_outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    reviewed_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    __mapper_args__ = {"version_id_col": row_version, "version_id_generator": False}


class AssessmentVersionRow(Base):
    __tablename__ = "assessment_versions"
    __table_args__ = (UniqueConstraint("claim_id", "assessment_version", name="ux_assessment_versions"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    assessment_version: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(8), nullable=False)
    flags: Mapped[str] = mapped_column(Text, nullable=False)
    requires_manual_review: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rationale: Mapped[str] = mapped_column(String(600), nullable=False)
    backend: Mapped[str] = mapped_column(String(32), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    guard_violations: Mapped[str] = mapped_column(Text, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class ProcessedEventRow(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class OutboxEventRow(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"


class AccessAuditRow(AccessAuditMixin, Base):
    """SEC-12 / FRD-BR-14."""
