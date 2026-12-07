"""Ports implemented by the infrastructure layer."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from collections.abc import Callable
from datetime import datetime
from typing import Protocol, Self

from customer_service.domain.entities import Account, AccountStatus, CustomerProfile
from customer_service.domain.kyc import KycRecord
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Role
from insurance_shared.security.tokens import IssuedToken

Clock = Callable[[], datetime]


class AccountRepository(Protocol):
    def get(self, account_id: str) -> Account | None: ...

    def get_by_email(self, email: str) -> Account | None: ...

    def add(self, account: Account) -> None: ...

    def save(self, account: Account) -> None: ...


class CustomerRepository(Protocol):
    def get(self, customer_id: str) -> CustomerProfile | None: ...

    def add(self, profile: CustomerProfile) -> None: ...

    def save(self, profile: CustomerProfile) -> None: ...

    def list(
        self, *, limit: int, offset: int, status: AccountStatus | None
    ) -> tuple[list[tuple[CustomerProfile, Account]], int]: ...


class KycRepository(Protocol):
    def get(self, customer_id: str) -> KycRecord | None: ...

    def save(self, record: KycRecord) -> None: ...

    def verified_identity_exists(self, *, pan_digest: str, aadhaar_digest: str, exclude_customer_id: str) -> bool: ...


class IdentityHasher(Protocol):
    """Keyed one-way digest of an identity number (SEC-14): the number itself is never stored."""

    def digest(self, kind: str, value: str) -> str: ...


class UnitOfWork(Protocol):
    """One business transaction. Events added here are persisted to the outbox atomically (AR-06)."""

    accounts: AccountRepository
    customers: CustomerRepository
    kyc: KycRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...


class PasswordHasherPort(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password: str, encoded: str) -> bool: ...


class TokenIssuerPort(Protocol):
    def issue(self, subject: str, role: Role, now: datetime | None = None) -> IssuedToken: ...
