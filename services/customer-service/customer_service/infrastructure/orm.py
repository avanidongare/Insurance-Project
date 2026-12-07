"""SQLAlchemy models — specs/database-schema.md."""

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from insurance_shared.audit import AccessAuditMixin
from insurance_shared.db import OutboxEventMixin, UTCDateTime


class Base(DeclarativeBase):
    pass


class AccountRow(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("role IN ('CUSTOMER','ADJUSTER','ADMIN')", name="ck_accounts_role"),
        CheckConstraint("status IN ('ACTIVE','DEACTIVATED')", name="ck_accounts_status"),
        Index("ix_accounts_role_status", "role", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class CustomerProfileRow(Base):
    __tablename__ = "customer_profiles"

    id: Mapped[str] = mapped_column(String(36), ForeignKey("accounts.id", ondelete="RESTRICT"), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str] = mapped_column(String(13), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    address_line1: Mapped[str] = mapped_column(String(200), nullable=False)
    address_line2: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    pincode: Mapped[str] = mapped_column(String(6), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class CustomerKycRow(Base):
    """CUS-BR-21…24. Never holds a full PAN or Aadhaar number (SEC-14)."""

    __tablename__ = "customer_kyc"
    __table_args__ = (CheckConstraint("status IN ('NOT_STARTED','VERIFIED','FAILED')", name="ck_customer_kyc_status"),)

    customer_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("customer_profiles.id", ondelete="RESTRICT"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    pan_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    aadhaar_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    pan_digest: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    aadhaar_digest: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    failure_reasons: Mapped[str | None] = mapped_column(String(200), nullable=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_failed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class AccessAuditRow(AccessAuditMixin, Base):
    """SEC-12 / CUS-BR-26."""


class OutboxEventRow(OutboxEventMixin, Base):
    __tablename__ = "outbox_events"
