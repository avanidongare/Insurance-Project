"""SQLAlchemy repositories and unit of work (maps rows <-> domain entities)."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from customer_service.domain.entities import Account, AccountStatus, Address, CustomerProfile
from customer_service.domain.errors import EmailAlreadyRegistered
from customer_service.domain.kyc import KycRecord, KycStatus
from customer_service.infrastructure.orm import AccountRow, CustomerKycRow, CustomerProfileRow, OutboxEventRow
from insurance_shared.errors import Conflict
from insurance_shared.security.principal import Role
from insurance_shared.uow import SqlUnitOfWorkBase


def _to_account(row: AccountRow) -> Account:
    return Account(
        id=row.id,
        email=row.email,
        password_hash=row.password_hash,
        role=Role(row.role),
        display_name=row.display_name,
        status=AccountStatus(row.status),
        failed_login_attempts=row.failed_login_attempts,
        locked_until=row.locked_until,
        last_login_at=row.last_login_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _account_values(a: Account) -> dict:
    return {
        "email": a.email,
        "password_hash": a.password_hash,
        "role": str(a.role),
        "display_name": a.display_name,
        "status": str(a.status),
        "failed_login_attempts": a.failed_login_attempts,
        "locked_until": a.locked_until,
        "last_login_at": a.last_login_at,
        "created_at": a.created_at,
        "updated_at": a.updated_at,
    }


def _to_profile(row: CustomerProfileRow) -> CustomerProfile:
    return CustomerProfile(
        id=row.id,
        full_name=row.full_name,
        phone=row.phone,
        date_of_birth=row.date_of_birth,
        address=Address(
            line1=row.address_line1, line2=row.address_line2, city=row.city, state=row.state, pincode=row.pincode
        ),
        version=row.version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _profile_values(p: CustomerProfile) -> dict:
    return {
        "full_name": p.full_name,
        "phone": p.phone,
        "date_of_birth": p.date_of_birth,
        "address_line1": p.address.line1,
        "address_line2": p.address.line2,
        "city": p.address.city,
        "state": p.address.state,
        "pincode": p.address.pincode,
        "version": p.version,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }


class SqlAccountRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, account_id: str) -> Account | None:
        row = self._s.get(AccountRow, account_id)
        return _to_account(row) if row else None

    def get_by_email(self, email: str) -> Account | None:
        row = self._s.scalar(select(AccountRow).where(AccountRow.email == email))
        return _to_account(row) if row else None

    def add(self, account: Account) -> None:
        self._s.add(AccountRow(id=account.id, **_account_values(account)))

    def save(self, account: Account) -> None:
        row = self._s.get(AccountRow, account.id)
        if row is None:
            raise LookupError(account.id)
        for key, value in _account_values(account).items():
            setattr(row, key, value)


class SqlCustomerRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, customer_id: str) -> CustomerProfile | None:
        row = self._s.get(CustomerProfileRow, customer_id)
        return _to_profile(row) if row else None

    def add(self, profile: CustomerProfile) -> None:
        self._s.add(CustomerProfileRow(id=profile.id, **_profile_values(profile)))

    def save(self, profile: CustomerProfile) -> None:
        row = self._s.get(CustomerProfileRow, profile.id)
        if row is None:
            raise LookupError(profile.id)
        if row.version != profile.version - 1:
            raise Conflict("The customer was modified concurrently; retry.", error_type="concurrent_modification")
        for key, value in _profile_values(profile).items():
            setattr(row, key, value)

    def list(
        self, *, limit: int, offset: int, status: AccountStatus | None
    ) -> tuple[list[tuple[CustomerProfile, Account]], int]:
        query = select(CustomerProfileRow, AccountRow).join(AccountRow, AccountRow.id == CustomerProfileRow.id)
        count_query = (
            select(func.count())
            .select_from(CustomerProfileRow)
            .join(AccountRow, AccountRow.id == CustomerProfileRow.id)
        )
        if status is not None:
            query = query.where(AccountRow.status == str(status))
            count_query = count_query.where(AccountRow.status == str(status))
        total = self._s.scalar(count_query) or 0
        rows = self._s.execute(
            query.order_by(CustomerProfileRow.created_at.desc(), CustomerProfileRow.id).limit(limit).offset(offset)
        ).all()
        return [(_to_profile(p), _to_account(a)) for p, a in rows], total


class SqlKycRepository:
    """CUS-BR-21…24."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, customer_id: str) -> KycRecord | None:
        row = self._s.get(CustomerKycRow, customer_id)
        if row is None:
            return None
        return KycRecord(
            customer_id=row.customer_id,
            status=KycStatus(row.status),
            pan_last4=row.pan_last4,
            aadhaar_last4=row.aadhaar_last4,
            pan_digest=row.pan_digest,
            aadhaar_digest=row.aadhaar_digest,
            failure_reasons=[r for r in (row.failure_reasons or "").split(",") if r],
            failed_attempts=row.failed_attempts,
            first_failed_at=row.first_failed_at,
            verified_at=row.verified_at,
            updated_at=row.updated_at,
        )

    def save(self, record: KycRecord) -> None:
        values = {
            "status": str(record.status),
            "pan_last4": record.pan_last4,
            "aadhaar_last4": record.aadhaar_last4,
            "pan_digest": record.pan_digest,
            "aadhaar_digest": record.aadhaar_digest,
            "failure_reasons": ",".join(record.failure_reasons)[:200] or None,
            "failed_attempts": record.failed_attempts,
            "first_failed_at": record.first_failed_at,
            "verified_at": record.verified_at,
            "updated_at": record.updated_at,
        }
        row = self._s.get(CustomerKycRow, record.customer_id)
        if row is None:
            self._s.add(CustomerKycRow(customer_id=record.customer_id, **values))
        else:
            for key, value in values.items():
                setattr(row, key, value)

    def verified_identity_exists(self, *, pan_digest: str, aadhaar_digest: str, exclude_customer_id: str) -> bool:
        query = select(func.count()).where(
            CustomerKycRow.status == str(KycStatus.VERIFIED),
            CustomerKycRow.customer_id != exclude_customer_id,
            or_(CustomerKycRow.pan_digest == pan_digest, CustomerKycRow.aadhaar_digest == aadhaar_digest),
        )
        return bool(self._s.scalar(query))


class SqlUnitOfWork(SqlUnitOfWorkBase):
    outbox_model = OutboxEventRow

    def _bind(self, session: Session) -> None:
        self.accounts = SqlAccountRepository(session)
        self.customers = SqlCustomerRepository(session)
        self.kyc = SqlKycRepository(session)

    def _translate_integrity_error(self, exc: IntegrityError) -> Exception | None:
        if "accounts.email" in str(exc.orig) or "ux_accounts_email" in str(exc.orig):
            return EmailAlreadyRegistered()  # CUS-BR-01 race between check and insert
        return None
