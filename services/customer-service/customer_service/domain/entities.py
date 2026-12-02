"""Aggregates: Account (identity) and CustomerProfile."""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from customer_service.domain.errors import AccountAlreadyDeactivated
from insurance_shared.security.principal import Role


class AccountStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DEACTIVATED = "DEACTIVATED"


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True, slots=True)
class Address:
    line1: str
    city: str
    state: str
    pincode: str
    line2: str | None = None


@dataclass(slots=True)
class Account:
    id: str
    email: str
    password_hash: str
    role: Role
    display_name: str
    status: AccountStatus = AccountStatus.ACTIVE
    failed_login_attempts: int = 0
    locked_until: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def is_active(self) -> bool:
        return self.status is AccountStatus.ACTIVE

    def is_locked(self, now: datetime) -> bool:
        return self.locked_until is not None and now < self.locked_until

    def register_failed_login(self, now: datetime, max_attempts: int, lockout: timedelta) -> None:
        """CUS-BR-08: lock after ``max_attempts`` consecutive failures."""
        if self.locked_until is not None and now >= self.locked_until:
            self.failed_login_attempts = 0
            self.locked_until = None
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= max_attempts:
            self.locked_until = now + lockout
        self.updated_at = now

    def register_successful_login(self, now: datetime) -> None:
        self.failed_login_attempts = 0
        self.locked_until = None
        self.last_login_at = now
        self.updated_at = now

    def change_password_hash(self, new_hash: str, now: datetime) -> None:
        self.password_hash = new_hash
        self.updated_at = now

    def deactivate(self, now: datetime) -> None:
        """CUS-BR-13."""
        if self.status is AccountStatus.DEACTIVATED:
            raise AccountAlreadyDeactivated()
        self.status = AccountStatus.DEACTIVATED
        self.updated_at = now


@dataclass(slots=True)
class CustomerProfile:
    id: str
    full_name: str
    phone: str
    date_of_birth: date
    address: Address
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def apply_update(
        self,
        now: datetime,
        *,
        full_name: str | None = None,
        phone: str | None = None,
        address: Address | None = None,
    ) -> list[str]:
        """Apply provided fields; return the names of fields that actually changed (CUS-BR-16)."""
        changed: list[str] = []
        if full_name is not None and full_name != self.full_name:
            self.full_name = full_name
            changed.append("full_name")
        if phone is not None and phone != self.phone:
            self.phone = phone
            changed.append("phone")
        if address is not None and address != self.address:
            self.address = replace(address)
            changed.append("address")
        if changed:
            self.version += 1
            self.updated_at = now
        return changed
