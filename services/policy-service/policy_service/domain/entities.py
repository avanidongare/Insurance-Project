"""Aggregates: Quote and Policy (state machine from context/insurance-domain.md)."""

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from policy_service.domain.errors import (
    InvalidStateTransition,
    PolicyAlreadyCancelled,
    PolicyCancelledCannotRenew,
    QuoteAlreadyUsed,
    QuoteExpired,
    RenewalGracePeriodElapsed,
    RenewalWindowNotOpen,
)
from policy_service.domain.pricing import PolicyType, Premium, VehicleType
from policy_service.domain.rules import term_end


class PolicyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class PolicyAction(StrEnum):
    PURCHASED = "PURCHASED"
    RENEWED = "RENEWED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


def new_id() -> str:
    return str(uuid.uuid4())


def new_policy_number(today: date) -> str:
    return f"POL-{today.year}-{secrets.token_hex(4).upper()}"


@dataclass(frozen=True, slots=True)
class Vehicle:
    registration_number: str
    vehicle_type: VehicleType
    make: str
    model: str
    manufacture_year: int
    engine_cc: int

    def age_on(self, day: date) -> int:
        return day.year - self.manufacture_year


@dataclass(slots=True)
class Quote:
    id: str
    customer_id: str
    policy_type: PolicyType
    vehicle: Vehicle
    idv: Decimal | None
    sum_insured: Decimal
    premium: Premium
    valid_until: datetime
    created_at: datetime
    used_at: datetime | None = None
    policy_id: str | None = None

    def consume(self, now: datetime, policy_id: str) -> None:
        """POL-BR-05: single use, time-limited."""
        if self.used_at is not None:
            raise QuoteAlreadyUsed()
        if now > self.valid_until:
            raise QuoteExpired()
        self.used_at = now
        self.policy_id = policy_id


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    policy_id: str
    action: PolicyAction
    from_status: PolicyStatus | None
    to_status: PolicyStatus
    actor_id: str
    occurred_at: datetime
    reason: str | None = None


@dataclass(slots=True)
class Policy:
    id: str
    policy_number: str
    customer_id: str
    quote_id: str
    policy_type: PolicyType
    vehicle: Vehicle
    idv: Decimal | None
    sum_insured: Decimal
    premium: Premium
    inception_date: date
    start_date: date
    end_date: date
    status: PolicyStatus = PolicyStatus.ACTIVE
    term_number: int = 1
    cancelled_at: datetime | None = None
    cancellation_reason: str | None = None
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.min)
    updated_at: datetime = field(default_factory=lambda: datetime.min)
    pending_history: list[HistoryEntry] = field(default_factory=list)

    def _transition(
        self, action: PolicyAction, to: PolicyStatus, actor: str, now: datetime, reason: str | None
    ) -> None:
        self.pending_history.append(HistoryEntry(self.id, action, self.status, to, actor, now, reason))
        self.status = to
        self.version += 1
        self.updated_at = now

    def is_due_for_expiry(self, today: date) -> bool:
        return self.status is PolicyStatus.ACTIVE and self.end_date < today

    def expire_if_due(self, today: date, now: datetime) -> bool:
        """POL-BR-09: returns True only on the ACTIVE -> EXPIRED transition (so the event is emitted once)."""
        if not self.is_due_for_expiry(today):
            return False
        self._transition(PolicyAction.EXPIRED, PolicyStatus.EXPIRED, "system", now, "end_date passed")
        return True

    def check_renewable(self, today: date, window_days: int, grace_days: int) -> date:
        """POL-BR-10..12. Returns the start date of the new term."""
        if self.status is PolicyStatus.CANCELLED:
            raise PolicyCancelledCannotRenew()  # BR-03
        if self.status is PolicyStatus.ACTIVE:
            if today < self.end_date - timedelta(days=window_days):
                raise RenewalWindowNotOpen(window_days)
            return self.end_date + timedelta(days=1)
        if today > self.end_date + timedelta(days=grace_days):
            raise RenewalGracePeriodElapsed(grace_days)
        return today

    def renew(self, new_start: date, premium: Premium, actor: str, now: datetime) -> None:
        """POL-BR-13. Call ``check_renewable`` first."""
        previous = self.status
        self.start_date = new_start
        self.end_date = term_end(new_start)
        self.premium = premium
        self.term_number += 1
        self.pending_history.append(
            HistoryEntry(self.id, PolicyAction.RENEWED, previous, PolicyStatus.ACTIVE, actor, now, None)
        )
        self.status = PolicyStatus.ACTIVE
        self.version += 1
        self.updated_at = now

    def cancel(self, reason: str, actor: str, now: datetime) -> None:
        """POL-BR-14."""
        if self.status is PolicyStatus.CANCELLED:
            raise PolicyAlreadyCancelled()
        if self.status is not PolicyStatus.ACTIVE:
            raise InvalidStateTransition(self.status.value, "cancel")
        self.cancelled_at = now
        self.cancellation_reason = reason
        self._transition(PolicyAction.CANCELLED, PolicyStatus.CANCELLED, actor, now, reason)
