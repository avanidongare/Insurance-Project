"""Ports implemented by the infrastructure layer."""

# ClaimRepository defines a method named ``list``; without postponed evaluation, later ``list[...]`` annotations in
# that class resolve to the method and fail at import on Python 3.12 (3.14 evaluates annotations lazily).
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, Self

from claim_service.domain.entities import Claim, ClaimStatus, Classification, CoverageAssessment, HistoryEntry
from claim_service.domain.rules import PolicySnapshot
from insurance_shared.messaging.envelope import EventEnvelope

Clock = Callable[[], datetime]


class PolicyGateway(Protocol):
    """Synchronous lookup in policy-service (AR-02, one hop). Raises PolicyServiceUnavailable on failure."""

    def get_policy(self, policy_id: str) -> PolicySnapshot | None: ...


class ClaimClassifier(Protocol):
    """Advisory AI triage (CLM-BR-13)."""

    def classify(
        self, *, description: str, amount: Decimal, policy_type: str, fir_number: str | None
    ) -> Classification: ...


class CoverageChecker(Protocol):
    """Advisory RAG coverage check (CLM-BR-21..24): retrieve policy clauses, then assess. Raises on any failure."""

    def check(
        self,
        *,
        claim_id: str,
        description: str,
        category: str | None,
        policy_type: str,
        amount: Decimal,
        now: datetime,
    ) -> CoverageAssessment: ...


class CoverageRepository(Protocol):
    def get(self, claim_id: str) -> CoverageAssessment | None: ...

    def save(self, assessment: CoverageAssessment) -> None: ...


class ClaimRepository(Protocol):
    def get(self, claim_id: str) -> Claim | None: ...

    def add(self, claim: Claim) -> None: ...

    def save(self, claim: Claim) -> None: ...

    def list(
        self,
        *,
        customer_id: str | None,
        status: ClaimStatus | None,
        policy_id: str | None,
        fraud_review_required: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Claim], int]: ...

    def exists_non_rejected(self, policy_id: str, incident_date: date) -> bool: ...

    def count_for_customer_since(self, customer_id: str, since: datetime) -> int: ...

    def open_for_policy(self, policy_id: str) -> list[Claim]: ...

    def history(self, claim_id: str) -> list[HistoryEntry]: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    claims: ClaimRepository
    coverage: CoverageRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...
