"""SQLAlchemy repositories and unit of work."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fraud_service.domain.entities import (
    Assessment,
    AssessmentResult,
    AssessmentVersion,
    ClaimFacts,
    Flag,
    ReviewOutcome,
    ReviewStatus,
    Trigger,
)
from fraud_service.infrastructure.orm import AssessmentRow, AssessmentVersionRow, OutboxEventRow, ProcessedEventRow
from insurance_shared.uow import SqlUnitOfWorkBase


def _flags_json(flags: list[Flag]) -> str:
    return json.dumps([{"code": f.code, "weight": f.weight, "reason": f.reason} for f in flags])


def _flags(raw: str) -> list[Flag]:
    return [Flag(**f) for f in json.loads(raw)]


def _to_entity(row: AssessmentRow) -> Assessment:
    return Assessment(
        claim_id=row.claim_id,
        claim_number=row.claim_number,
        customer_id=row.customer_id,
        facts=ClaimFacts.from_event(json.loads(row.facts)),
        created_at=row.created_at,
        updated_at=row.updated_at,
        assessment_version=row.assessment_version,
        risk_score=row.risk_score,
        risk_level=row.risk_level,
        flags=_flags(row.flags),
        requires_manual_review=row.requires_manual_review,
        rationale=row.rationale,
        backend=row.backend,
        prompt_version=row.prompt_version,
        duplicate_document=row.duplicate_document,
        review_status=ReviewStatus(row.review_status),
        review_outcome=ReviewOutcome(row.review_outcome) if row.review_outcome else None,
        reviewed_by=row.reviewed_by,
        review_notes=row.review_notes,
        reviewed_at=row.reviewed_at,
        reviewed_version=row.reviewed_version,
        row_version=row.row_version,
    )


def _values(a: Assessment) -> dict:
    return {
        "claim_number": a.claim_number, "customer_id": a.customer_id, "facts": json.dumps(a.facts.to_json()),
        "assessment_version": a.assessment_version, "risk_score": a.risk_score, "risk_level": a.risk_level,
        "flags": _flags_json(a.flags), "requires_manual_review": a.requires_manual_review,
        "rationale": a.rationale[:600], "backend": a.backend, "prompt_version": a.prompt_version,
        "duplicate_document": a.duplicate_document, "review_status": a.review_status.value,
        "review_outcome": a.review_outcome.value if a.review_outcome else None, "reviewed_by": a.reviewed_by,
        "review_notes": a.review_notes, "reviewed_at": a.reviewed_at, "reviewed_version": a.reviewed_version,
        "row_version": a.row_version, "created_at": a.created_at, "updated_at": a.updated_at,
    }  # fmt: skip


class SqlAssessmentRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _flush_versions(self, a: Assessment) -> None:
        for v in a.pending_versions:
            r = v.result
            self._s.add(AssessmentVersionRow(
                claim_id=v.claim_id, assessment_version=v.assessment_version, trigger=v.trigger.value,
                risk_score=r.risk_score, risk_level=r.risk_level, flags=_flags_json(r.flags),
                requires_manual_review=r.requires_manual_review, rationale=r.rationale[:600], backend=r.backend,
                prompt_version=r.prompt_version, latency_ms=r.latency_ms, cost_usd=r.cost_usd,
                guard_violations=json.dumps(r.guard_violations), assessed_at=v.assessed_at,
            ))  # fmt: skip
        a.pending_versions.clear()

    def get(self, claim_id: str) -> Assessment | None:
        row = self._s.get(AssessmentRow, claim_id)
        return _to_entity(row) if row else None

    def add(self, assessment: Assessment) -> None:
        self._s.add(AssessmentRow(claim_id=assessment.claim_id, **_values(assessment)))
        self._flush_versions(assessment)

    def save(self, assessment: Assessment) -> None:
        row = self._s.get(AssessmentRow, assessment.claim_id)
        assert row is not None
        for key, value in _values(assessment).items():
            setattr(row, key, value)
        self._flush_versions(assessment)

    def list(
        self,
        *,
        review_status: ReviewStatus | None,
        risk_level: str | None,
        requires_manual_review: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Assessment], int]:
        conditions = []
        if review_status is not None:
            conditions.append(AssessmentRow.review_status == review_status.value)
        if risk_level is not None:
            conditions.append(AssessmentRow.risk_level == risk_level)
        if requires_manual_review is not None:
            conditions.append(AssessmentRow.requires_manual_review == requires_manual_review)
        total = self._s.scalar(select(func.count()).select_from(AssessmentRow).where(*conditions)) or 0
        query = (
            select(AssessmentRow)
            .where(*conditions)
            .order_by(AssessmentRow.risk_score.desc(), AssessmentRow.created_at, AssessmentRow.claim_id)
            .limit(limit)
            .offset(offset)
        )
        return [_to_entity(r) for r in self._s.scalars(query)], total

    def versions(self, claim_id: str) -> list[AssessmentVersion]:
        rows = self._s.scalars(
            select(AssessmentVersionRow)
            .where(AssessmentVersionRow.claim_id == claim_id)
            .order_by(AssessmentVersionRow.assessment_version)
        )
        return [
            AssessmentVersion(
                claim_id=r.claim_id,
                assessment_version=r.assessment_version,
                trigger=Trigger(r.trigger),
                result=AssessmentResult(
                    risk_score=r.risk_score,
                    risk_level=r.risk_level,
                    flags=_flags(r.flags),
                    requires_manual_review=r.requires_manual_review,
                    rationale=r.rationale,
                    backend=r.backend,
                    prompt_version=r.prompt_version,
                    latency_ms=r.latency_ms,
                    cost_usd=r.cost_usd,
                    guard_violations=json.loads(r.guard_violations),
                ),
                assessed_at=r.assessed_at,
            )
            for r in rows
        ]


class SqlProcessedEventRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def exists(self, event_id: str) -> bool:
        return self._s.get(ProcessedEventRow, event_id) is not None

    def add(self, event_id: str, event_type: str, at: datetime) -> None:
        self._s.add(ProcessedEventRow(event_id=event_id, event_type=event_type, processed_at=at))


class SqlUnitOfWork(SqlUnitOfWorkBase):
    outbox_model = OutboxEventRow

    def _bind(self, session: Session) -> None:
        self.assessments = SqlAssessmentRepository(session)
        self.processed_events = SqlProcessedEventRepository(session)
