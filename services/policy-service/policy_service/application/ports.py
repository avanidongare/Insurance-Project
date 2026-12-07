"""Ports implemented by the infrastructure layer."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol, Self

from insurance_shared.messaging.envelope import EventEnvelope
from policy_service.domain.assistant import AssistantDraft, ChatTurn
from policy_service.domain.entities import HistoryEntry, Policy, PolicyStatus, Quote
from policy_service.domain.wording import ClausePassage, WordingSearchResult

Clock = Callable[[], datetime]


class QuoteRepository(Protocol):
    def get(self, quote_id: str) -> Quote | None: ...

    def add(self, quote: Quote) -> None: ...

    def save(self, quote: Quote) -> None: ...


class PolicyRepository(Protocol):
    def get(self, policy_id: str) -> Policy | None: ...

    def add(self, policy: Policy) -> None: ...

    def save(self, policy: Policy) -> None: ...

    def list(
        self, *, customer_id: str | None, status: PolicyStatus | None, limit: int, offset: int
    ) -> tuple[list[Policy], int]: ...

    def find_active_by_registration(self, registration_number: str) -> list[Policy]: ...

    def due_for_expiry(self, today: date, *, customer_id: str | None, limit: int) -> list[Policy]: ...

    def history(self, policy_id: str) -> list[HistoryEntry]: ...


class CustomerStatusRepository(Protocol):
    def is_deactivated(self, customer_id: str) -> bool: ...

    def mark_deactivated(self, customer_id: str, at: datetime) -> None: ...


class CustomerKycGateway(Protocol):
    """POL-BR-27: the customer's KYC status from customer-service (None = unknown customer).
    Raises ``CustomerServiceUnavailable`` when customer-service cannot answer."""

    def kyc_status(self, customer_id: str) -> str | None: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    quotes: QuoteRepository
    policies: PolicyRepository
    customers: CustomerStatusRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...


class WordingIndex(Protocol):
    """Clause retrieval over the packaged policy wordings (POL-BR-22)."""

    def search(self, policy_type: str, query: str, category: str | None, k: int) -> WordingSearchResult: ...


class PolicyAssistant(Protocol):
    """Generation step of the policy assistant (POL-BR-32/33). Never raises for an LLM failure: falls back to rules."""

    def answer(
        self,
        *,
        question: str,
        history: tuple[ChatTurn, ...],
        policy_type: str,
        passages: tuple[ClausePassage, ...],
        audit_resource: tuple[str, str | None],
    ) -> AssistantDraft: ...
