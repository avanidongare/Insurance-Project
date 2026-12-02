"""Ports implemented by the infrastructure layer."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from collections.abc import Callable
from datetime import datetime
from typing import Protocol, Self

from fraud_service.domain.entities import Assessment, AssessmentResult, AssessmentVersion, ClaimFacts, ReviewStatus
from insurance_shared.messaging.envelope import EventEnvelope

Clock = Callable[[], datetime]


class FraudAssessor(Protocol):
    """Fraud Detection Agent with fail-safe fallback (FRD-BR-03/04)."""

    def assess(self, facts: ClaimFacts, *, duplicate_document: bool) -> AssessmentResult: ...


class AssessmentRepository(Protocol):
    def get(self, claim_id: str) -> Assessment | None: ...

    def add(self, assessment: Assessment) -> None: ...

    def save(self, assessment: Assessment) -> None: ...

    def list(
        self,
        *,
        review_status: ReviewStatus | None,
        risk_level: str | None,
        requires_manual_review: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Assessment], int]: ...

    def versions(self, claim_id: str) -> list[AssessmentVersion]: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    assessments: AssessmentRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def add_event(self, event: EventEnvelope) -> None: ...

    def commit(self) -> None: ...
