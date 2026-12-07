"""SQLAlchemy models — specs/database-schema.md."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.audit import AccessAuditMixin
from insurance_shared.db import OutboxEventMixin, ProcessedEventMixin, UTCDateTime

Money = Numeric(12, 2, asdecimal=True)


class Base(DeclarativeBase):
    pass


class _VehicleAndPremiumColumns:
    registration_number: Mapped[str] = mapped_column(String(12), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(16), nullable=False)
    make: Mapped[str] = mapped_column(String(50), nullable=False)
    model: Mapped[str] = mapped_column(String(50), nullable=False)
    manufacture_year: Mapped[int] = mapped_column(Integer, nullable=False)
    engine_cc: Mapped[int] = mapped_column(Integer, nullable=False)
    idv: Mapped[Decimal | None] = mapped_column(Money, nullable=True)
    sum_insured: Mapped[Decimal] = mapped_column(Money, nullable=False)
    tp_premium: Mapped[Decimal] = mapped_column(Money, nullable=False)
    od_premium: Mapped[Decimal] = mapped_column(Money, nullable=False)
    net_premium: Mapped[Decimal] = mapped_column(Money, nullable=False)
    gst: Mapped[Decimal] = mapped_column(Money, nullable=False)
    total_premium: Mapped[Decimal] = mapped_column(Money, nullable=False)


class QuoteRow(_VehicleAndPremiumColumns, Base):
    __tablename__ = "quotes"
    __table_args__ = (CheckConstraint("policy_type IN ('COMPREHENSIVE','THIRD_PARTY')", name="ck_quotes_type"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    policy_type: Mapped[str] = mapped_column(String(16), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    policy_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class PolicyRow(_VehicleAndPremiumColumns, Base):
    __tablename__ = "policies"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE','EXPIRED','CANCELLED')", name="ck_policies_status"),
        CheckConstraint("policy_type IN ('COMPREHENSIVE','THIRD_PARTY')", name="ck_policies_type"),
        Index("ix_policies_customer_created", "customer_id", "created_at"),
        Index("ix_policies_status_end", "status", "end_date"),
        Index("ix_policies_registration_status", "registration_number", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    policy_number: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    quote_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    policy_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    inception_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    term_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    # POL-BR-20: UPDATE ... WHERE version = <loaded>; zero rows -> StaleDataError -> 409.
    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class PolicyHistoryRow(Base):
    __tablename__ = "policy_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    policy_id: Mapped[str] = mapped_column(String(36), ForeignKey("policies.id"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class DeactivatedCustomerRow(Base):
    __tablename__ = "deactivated_customers"

    customer_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    deactivated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class ProcessedEventRow(ProcessedEventMixin, Base):
    __tablename__ = "processed_events"


class OutboxEventRow(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"


class AccessAuditRow(AccessAuditMixin, Base):
    """SEC-12 / POL-BR-28."""
