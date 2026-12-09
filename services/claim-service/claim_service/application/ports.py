"""Ports implemented by the infrastructure layer."""

# ClaimRepository defines a method named ``list``; without postponed evaluation, later ``list[...]`` annotations in
# that class resolve to the method and fail at import on Python 3.12 (3.14 evaluates annotations lazily).
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, Self

from claim_service.application.dto import SupportFacts, SupportOutcome
from claim_service.domain.entities import (
    Claim,
    ClaimHistorySummary,
    ClaimStatus,
    Classification,
    CoverageAssessment,
    CustomerSnapshot,
    DecisionFacts,
    DecisionOutcome,
    DecisionRecord,
    DocumentFact,
    HistoryEntry,
)
from claim_service.domain.rules import PolicySnapshot
from insurance_shared.messaging.envelope import EventEnvelope

Clock = Callable[[], datetime]


class PolicyGateway(Protocol):
    """Synchronous lookup in policy-service (AR-02, one hop). Raises PolicyServiceUnavailable on failure."""

    def get_policy(self, policy_id: str) -> PolicySnapshot | None: ...


class CustomerGateway(Protocol):
    """customer-service internal lookup (CLM-BR-31, AR-02). None for an unknown customer; raises
    CustomerServiceUnavailable on any failure."""

    def get_customer(self, customer_id: str) -> CustomerSnapshot | None: ...


class DecisionRecommender(Protocol):
    """Advisory Claim Decision Agent (CLM-BR-31..33). Raises on any failure."""

    def recommend(self, facts: DecisionFacts) -> DecisionOutcome: ...


class SupportResponder(Protocol):
    """Customer Support Agent (CLM-BR-42..45). Falls back to rules itself; never raises for an LLM failure."""

    def answer(self, *, claim_id: str, question: str, facts: SupportFacts) -> SupportOutcome: ...


class ClaimClassifier(Protocol):
    """Advisory AI triage (CLM-BR-13)."""

    def classify(
        self,
        *,
        description: str,
        amount: Decimal,
        policy_type: str,
        fir_number: str | None,
        claim_id: str | None = None,  # for the SEC-12 ai_input audit row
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


class DocumentFactRepository(Protocol):
    def upsert(self, fact: DocumentFact) -> None: ...

    def list_for_claim(self, claim_id: str) -> list[DocumentFact]: ...


class DecisionRepository(Protocol):
    def get(self, claim_id: str) -> DecisionRecord | None: ...

    def save(self, record: DecisionRecord) -> None: ...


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

    def cover_totals(self, policy_id: str, term_start: date, term_end: date) -> tuple[Decimal, Decimal]:
        """CLM-BR-38: (approved, pending) for claims whose incident date lies in the term."""
        ...

    def history(self, claim_id: str) -> list[HistoryEntry]: ...

    def history_summary(self, customer_id: str, *, exclude_claim_id: str, since: datetime) -> ClaimHistorySummary: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    claims: ClaimRepository
    coverage: CoverageRepository
    documents: DocumentFactRepository
    decisions: DecisionRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...
