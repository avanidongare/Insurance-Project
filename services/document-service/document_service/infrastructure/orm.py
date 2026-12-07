"""SQLAlchemy models — specs/database-schema.md."""

from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, Integer, String, Text, UniqueConstraint, false
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.audit import AccessAuditMixin
from insurance_shared.db import OutboxEventMixin, ProcessedEventMixin, UTCDateTime


class Base(DeclarativeBase):
    pass


class DocumentRow(Base):
    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("claim_id", "sha256", name="ux_documents_claim_sha256"),  # DOC-BR-06
        CheckConstraint(
            "validation_status IN ('VALID','INVALID','PENDING','NOT_REQUIRED')", name="ck_documents_status"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(64), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    duplicate_document: Mapped[bool] = mapped_column(Boolean, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(16), nullable=False)
    detected_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    issues: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    extracted_fields: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    validated_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validated_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class ClaimProjectionRow(Base):
    __tablename__ = "claim_projection"

    claim_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(20), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    incident_date: Mapped[date] = mapped_column(Date, nullable=False)
    vehicle_registration: Mapped[str | None] = mapped_column(String(12), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    # v1.1 (DOC-BR-16): server default so existing databases gain it via add_missing_columns
    injury_involved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false(), default=False)


class ProcessedEventRow(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class OutboxEventRow(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"


class AccessAuditRow(AccessAuditMixin, Base):
    """SEC-12 / DOC-BR-19."""
