"""Use cases for fraud-service."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from fraud_service import SERVICE_NAME
from fraud_service.application.ports import Clock, FraudAssessor, UnitOfWork
from fraud_service.domain.entities import (
    Assessment,
    AssessmentVersion,
    ClaimFacts,
    ReviewOutcome,
    ReviewStatus,
    Trigger,
)
from fraud_service.domain.errors import AssessmentNotFound
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role

logger = logging.getLogger(__name__)
STAFF = (Role.ADJUSTER, Role.ADMIN)


@dataclass(frozen=True, slots=True)
class AssessmentView:
    assessment: Assessment
    versions: list[AssessmentVersion]


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    limit: int
    offset: int


class FraudApplicationService:
    def __init__(self, uow_factory: Callable[[], UnitOfWork], assessor: FraudAssessor, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._assessor = assessor
        self._clock = clock
        self._handlers = {"claim.submitted": self._on_claim_submitted, "document.uploaded": self._on_document_uploaded}

    @property
    def consumed_event_types(self) -> list[str]:
        return sorted(self._handlers)

    # ------------------------------------------------------------------ consumed events
    def handle_event(self, event: EventEnvelope) -> bool:
        """Idempotent dispatch (AR-07). False for duplicates / unexpected types; raises to trigger retry/DLQ."""
        handler = self._handlers.get(event.event_type)
        if handler is None:
            return False
        now = self._clock()
        with self._uow_factory() as uow:
            if uow.processed_events.exists(event.event_id):
                return False
            handler(event, now, uow)
            uow.processed_events.add(event.event_id, event.event_type, now)
            uow.commit()
        return True

    def _on_claim_submitted(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        """FRD-BR-01..04."""
        facts = ClaimFacts.from_event(event.data)
        if uow.assessments.get(facts.claim_id) is not None:
            logger.info("claim already assessed; ignoring", extra={"claim_id": facts.claim_id})
            return
        result = self._assessor.assess(facts, duplicate_document=False)  # raises -> retry/DLQ, nothing stored
        assessment = Assessment(facts.claim_id, facts.claim_number, facts.customer_id, facts, now, now)
        assessment.apply(result, Trigger.CLAIM_SUBMITTED, now)
        uow.assessments.add(assessment)
        uow.add_event(self._assessed_event(assessment, now))
        logger.info(
            "claim assessed",
            extra={
                "event": "fraud.assessed",
                "claim_id": facts.claim_id,
                "risk_score": result.risk_score,
                "requires_manual_review": result.requires_manual_review,
                "backend": result.backend,
            },
        )

    def _on_document_uploaded(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        """FRD-BR-05: re-assess on a duplicate document; publish only if the outcome changed."""
        if not event.data.get("duplicate_document"):
            return
        assessment = uow.assessments.get(event.data["claim_id"])
        if assessment is None:
            raise AssessmentNotFound()  # retried until claim.submitted has been processed
        if not assessment.mark_duplicate_document(now):
            return  # duplicate evidence already taken into account
        result = self._assessor.assess(assessment.facts, duplicate_document=True)
        if result.same_outcome_as(assessment):
            uow.assessments.save(assessment)
            return
        assessment.apply(result, Trigger.DUPLICATE_DOCUMENT, now)
        uow.assessments.save(assessment)
        uow.add_event(self._assessed_event(assessment, now))
        logger.warning(
            "claim re-assessed after duplicate document",
            extra={
                "claim_id": assessment.claim_id,
                "assessment_version": assessment.assessment_version,
                "risk_score": assessment.risk_score,
                "review_status": assessment.review_status.value,
            },
        )

    # ------------------------------------------------------------------ staff API
    def get(self, principal: Principal, claim_id: str) -> AssessmentView:
        self._require_staff(principal)
        with self._uow_factory() as uow:
            assessment = uow.assessments.get(claim_id)
            if assessment is None:
                raise AssessmentNotFound()
            return AssessmentView(assessment, uow.assessments.versions(claim_id))

    def list(
        self,
        principal: Principal,
        *,
        review_status: ReviewStatus | None,
        risk_level: str | None,
        requires_manual_review: bool | None,
        limit: int,
        offset: int,
    ) -> Page[AssessmentView]:
        """FRD-BR-09 review queue."""
        self._require_staff(principal)
        with self._uow_factory() as uow:
            items, total = uow.assessments.list(
                review_status=review_status,
                risk_level=risk_level,
                requires_manual_review=requires_manual_review,
                limit=limit,
                offset=offset,
            )
            views = [AssessmentView(a, uow.assessments.versions(a.claim_id)) for a in items]
        return Page(views, total, limit, offset)

    def review(self, principal: Principal, claim_id: str, outcome: ReviewOutcome, notes: str) -> AssessmentView:
        """FRD-BR-07."""
        self._require_staff(principal)
        now = self._clock()
        with self._uow_factory() as uow:
            assessment = uow.assessments.get(claim_id)
            if assessment is None:
                raise AssessmentNotFound()
            assessment.record_review(outcome, notes, principal.subject, now)
            uow.assessments.save(assessment)
            uow.add_event(
                EventEnvelope.create(
                    "fraud.review_completed",
                    SERVICE_NAME,
                    {
                        "claim_id": claim_id,
                        "outcome": outcome.value,
                        "reviewer_id": principal.subject,
                        "assessment_version": assessment.assessment_version,
                    },
                    occurred_at=now,
                )
            )
            uow.commit()
            versions = uow.assessments.versions(claim_id)
        logger.info(
            "fraud review completed",
            extra={"claim_id": claim_id, "outcome": outcome.value, "actor_id": principal.subject},
        )
        return AssessmentView(assessment, versions)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _require_staff(principal: Principal) -> None:
        """FRD-BR-08 (also enforced at the API boundary)."""
        if principal.role not in STAFF:
            raise AssessmentNotFound()

    @staticmethod
    def _assessed_event(a: Assessment, now: datetime) -> EventEnvelope:
        return EventEnvelope.create(
            "fraud.assessed",
            SERVICE_NAME,
            {
                "claim_id": a.claim_id,
                "assessment_version": a.assessment_version,
                "risk_score": a.risk_score,
                "risk_level": a.risk_level,
                "flags": sorted(f.code for f in a.flags),
                "requires_manual_review": a.requires_manual_review,
            },
            occurred_at=now,
        )
