"""SQLAlchemy repositories and unit of work (maps rows <-> domain entities)."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

import json
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from claim_service.domain.entities import (
    OPEN_STATUSES,
    CitedClause,
    Claim,
    ClaimHistorySummary,
    ClaimStatus,
    Classification,
    CoverageAssessment,
    CoverageVerdict,
    DecisionOutcome,
    DecisionReason,
    DecisionRecommendation,
    DecisionRecord,
    DocumentFact,
    FraudReviewOutcome,
    HistoryEntry,
)
from claim_service.infrastructure.orm import (
    ClaimDocumentRow,
    ClaimHistoryRow,
    ClaimRow,
    CoverageAssessmentRow,
    DecisionRecommendationRow,
    OutboxEventRow,
    ProcessedEventRow,
)
from insurance_shared.uow import SqlUnitOfWorkBase

_SCALAR_FIELDS = (
    "claim_number", "customer_id", "policy_id", "policy_number", "policy_type", "policy_start_date",
    "policy_end_date", "sum_insured", "vehicle_registration", "incident_date", "incident_time",
    "incident_location", "description",
    "claim_amount", "approved_amount", "fir_number", "has_witness", "injury_involved", "reported_date",
    "late_reported",
    "prior_claims_12m", "fir_required", "fir_document_received", "fraud_review_required", "fraud_risk_score",
    "fraud_risk_level", "fraud_assessed_at", "fraud_assessment_version", "fraud_reviewed_version",
    "fraud_confirmed", "policy_cancelled", "adjuster_id", "rejection_reason",
    "settlement_reference", "closed_at", "version", "created_at", "updated_at",
)  # fmt: skip


def _to_entity(row: ClaimRow) -> Claim:
    classification = None
    if row.category is not None:
        classification = Classification(
            category=row.category,
            severity=row.severity or "",
            confidence=row.ai_confidence or 0.0,
            rationale=row.ai_rationale or "",
            prompt_version=row.ai_prompt_version or "",
            fir_recommended=bool(row.ai_fir_recommended),
        )
    claim = Claim(
        id=row.id,
        status=ClaimStatus(row.status),
        classification=classification,
        fraud_flags=json.loads(row.fraud_flags),
        fraud_review_outcome=FraudReviewOutcome(row.fraud_review_outcome) if row.fraud_review_outcome else None,
        **{name: getattr(row, name) for name in _SCALAR_FIELDS},
    )
    return claim


def _values(c: Claim) -> dict:
    values = {name: getattr(c, name) for name in _SCALAR_FIELDS}
    ai = c.classification
    values |= {
        "status": c.status.value,
        "fraud_flags": json.dumps(c.fraud_flags),
        "fraud_review_outcome": c.fraud_review_outcome.value if c.fraud_review_outcome else None,
        "category": ai.category if ai else None,
        "severity": ai.severity if ai else None,
        "ai_confidence": ai.confidence if ai else None,
        "ai_rationale": ai.rationale[:500] if ai else None,
        "ai_prompt_version": ai.prompt_version if ai else None,
        "ai_fir_recommended": ai.fir_recommended if ai else None,
    }
    return values


class SqlClaimRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _flush_history(self, claim: Claim) -> None:
        for e in claim.pending_history:
            self._s.add(
                ClaimHistoryRow(
                    claim_id=e.claim_id,
                    from_status=e.from_status.value if e.from_status else None,
                    to_status=e.to_status.value,
                    actor_id=e.actor_id,
                    reason=e.reason,
                    occurred_at=e.occurred_at,
                )
            )
        claim.pending_history.clear()

    def get(self, claim_id: str) -> Claim | None:
        row = self._s.get(ClaimRow, claim_id)
        return _to_entity(row) if row else None

    def add(self, claim: Claim) -> None:
        self._s.add(ClaimRow(id=claim.id, **_values(claim)))
        self._s.flush()
        self._flush_history(claim)

    def save(self, claim: Claim) -> None:
        row = self._s.get(ClaimRow, claim.id)
        assert row is not None
        for key, value in _values(claim).items():
            setattr(row, key, value)
        self._flush_history(claim)

    def list(
        self,
        *,
        customer_id: str | None,
        status: ClaimStatus | None,
        policy_id: str | None,
        fraud_review_required: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[Claim], int]:
        conditions = []
        if customer_id is not None:
            conditions.append(ClaimRow.customer_id == customer_id)
        if status is not None:
            conditions.append(ClaimRow.status == status.value)
        if policy_id is not None:
            conditions.append(ClaimRow.policy_id == policy_id)
        if fraud_review_required is not None:
            conditions.append(ClaimRow.fraud_review_required == fraud_review_required)
        total = self._s.scalar(select(func.count()).select_from(ClaimRow).where(*conditions)) or 0
        rows = self._s.scalars(
            select(ClaimRow)
            .where(*conditions)
            .order_by(ClaimRow.created_at.desc(), ClaimRow.id)
            .limit(limit)
            .offset(offset)
        )
        return [_to_entity(r) for r in rows], total

    def cover_totals(self, policy_id: str, term_start: date, term_end: date) -> tuple[Decimal, Decimal]:
        """CLM-BR-38: approved = APPROVED + approved-then-CLOSED; pending = SUBMITTED + IN_REVIEW."""
        approved_states = (ClaimStatus.APPROVED.value, ClaimStatus.CLOSED.value)
        pending_states = (ClaimStatus.SUBMITTED.value, ClaimStatus.IN_REVIEW.value)
        approved, pending = self._s.execute(
            select(
                func.sum(
                    case(
                        (
                            ClaimRow.status.in_(approved_states) & ClaimRow.approved_amount.is_not(None),
                            ClaimRow.approved_amount,
                        ),
                        else_=0,
                    )
                ),
                func.sum(case((ClaimRow.status.in_(pending_states), ClaimRow.claim_amount), else_=0)),
            ).where(
                ClaimRow.policy_id == policy_id,
                ClaimRow.incident_date >= term_start,
                ClaimRow.incident_date <= term_end,
            )
        ).one()
        return _money(approved), _money(pending)

    def exists_non_rejected(self, policy_id: str, incident_date: date) -> bool:
        return (
            self._s.scalar(
                select(func.count())
                .select_from(ClaimRow)
                .where(
                    ClaimRow.policy_id == policy_id,
                    ClaimRow.incident_date == incident_date,
                    ClaimRow.status != ClaimStatus.REJECTED.value,
                    ClaimRow.rejection_reason.is_(None),  # REJECTED -> CLOSED keeps its reason
                )
            )
            or 0
        ) > 0

    def count_for_customer_since(self, customer_id: str, since: datetime) -> int:
        return (
            self._s.scalar(
                select(func.count())
                .select_from(ClaimRow)
                .where(ClaimRow.customer_id == customer_id, ClaimRow.created_at >= since)
            )
            or 0
        )

    def open_for_policy(self, policy_id: str) -> list[Claim]:
        rows = self._s.scalars(
            select(ClaimRow).where(
                ClaimRow.policy_id == policy_id, ClaimRow.status.in_([s.value for s in OPEN_STATUSES])
            )
        )
        return [_to_entity(r) for r in rows]

    def history_summary(self, customer_id: str, *, exclude_claim_id: str, since: datetime) -> ClaimHistorySummary:
        """CLM-BR-31 input 4. A claim counts as rejected once it has a rejection reason (also after CLOSED)."""
        row = self._s.execute(
            select(
                func.count(),
                func.coalesce(func.sum(case((ClaimRow.created_at >= since, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ClaimRow.rejection_reason.is_not(None), 1), else_=0)), 0),
                func.coalesce(func.sum(case((ClaimRow.fraud_confirmed.is_(True), 1), else_=0)), 0),
            ).where(ClaimRow.customer_id == customer_id, ClaimRow.id != exclude_claim_id)
        ).one()
        return ClaimHistorySummary(total=row[0], last_12_months=row[1], rejected=row[2], confirmed_fraud=row[3])

    def history(self, claim_id: str) -> list[HistoryEntry]:
        rows = self._s.scalars(
            select(ClaimHistoryRow).where(ClaimHistoryRow.claim_id == claim_id).order_by(ClaimHistoryRow.id)
        )
        return [
            HistoryEntry(
                claim_id=r.claim_id,
                from_status=ClaimStatus(r.from_status) if r.from_status else None,
                to_status=ClaimStatus(r.to_status),
                actor_id=r.actor_id,
                occurred_at=r.occurred_at,
                reason=r.reason,
            )
            for r in rows
        ]


class SqlDocumentFactRepository:
    """CLM-BR-30: one row per document; a later document.validated replaces it."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def upsert(self, fact: DocumentFact) -> None:
        self._s.merge(
            ClaimDocumentRow(
                document_id=fact.document_id,
                claim_id=fact.claim_id,
                doc_type=fact.doc_type,
                is_valid=fact.is_valid,
                issues=json.dumps(list(fact.issues)),
                validated_at=fact.validated_at,
            )
        )

    def list_for_claim(self, claim_id: str) -> list[DocumentFact]:
        rows = self._s.scalars(
            select(ClaimDocumentRow)
            .where(ClaimDocumentRow.claim_id == claim_id)
            .order_by(ClaimDocumentRow.validated_at, ClaimDocumentRow.document_id)
        )
        return [
            DocumentFact(r.document_id, r.claim_id, r.doc_type, r.is_valid, tuple(json.loads(r.issues)), r.validated_at)
            for r in rows
        ]


class SqlDecisionRepository:
    """CLM-BR-34: one recommendation per claim; a re-run replaces it."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, claim_id: str) -> DecisionRecord | None:
        row = self._s.get(DecisionRecommendationRow, claim_id)
        if row is None:
            return None
        outcome = DecisionOutcome(
            recommendation=DecisionRecommendation(row.recommendation),
            confidence=row.confidence,
            reasons=tuple(DecisionReason(**r) for r in json.loads(row.reasons)),
            missing_information=tuple(json.loads(row.missing_information)),
            rationale=row.rationale,
            ai_backend=row.ai_backend,
            prompt_version=row.prompt_version,
            guard_violations=tuple(json.loads(row.guard_violations)),
        )
        return DecisionRecord(
            claim_id=row.claim_id,
            outcome=outcome,
            inputs=json.loads(row.inputs),
            requested_by=row.requested_by,
            recommended_at=row.recommended_at,
            adjuster_decision=row.adjuster_decision,
            adjuster_agreed=row.adjuster_agreed,
            decided_at=row.decided_at,
        )

    def save(self, r: DecisionRecord) -> None:
        o = r.outcome
        self._s.merge(
            DecisionRecommendationRow(
                claim_id=r.claim_id,
                recommendation=o.recommendation.value,
                confidence=o.confidence,
                reasons=json.dumps([{"code": x.code, "detail": x.detail} for x in o.reasons]),
                missing_information=json.dumps(list(o.missing_information)),
                rationale=o.rationale[:500],
                inputs=json.dumps(r.inputs, default=str),
                ai_backend=o.ai_backend[:16],
                prompt_version=o.prompt_version[:64],
                guard_violations=json.dumps(list(o.guard_violations)),
                requested_by=r.requested_by,
                recommended_at=r.recommended_at,
                adjuster_decision=r.adjuster_decision,
                adjuster_agreed=r.adjuster_agreed,
                decided_at=r.decided_at,
            )
        )


class SqlCoverageRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, claim_id: str) -> CoverageAssessment | None:
        row = self._s.get(CoverageAssessmentRow, claim_id)
        if row is None:
            return None
        return CoverageAssessment(
            claim_id=row.claim_id,
            verdict=CoverageVerdict(row.verdict),
            confidence=row.confidence,
            rationale=row.rationale,
            cited_clauses=tuple(CitedClause(**c) for c in json.loads(row.cited_clauses)),
            exclusions_triggered=tuple(json.loads(row.exclusions_triggered)),
            evidence=tuple(json.loads(row.evidence)),
            retrieved_clause_ids=tuple(json.loads(row.retrieved_clause_ids)),
            policy_type=row.policy_type,
            wording_version=row.wording_version,
            ai_backend=row.ai_backend,
            prompt_version=row.prompt_version,
            guard_violations=tuple(json.loads(row.guard_violations)),
            assessed_at=row.assessed_at,
        )

    def save(self, a: CoverageAssessment) -> None:
        """Insert or replace (CLM-BR-21: one assessment per claim, a re-run replaces it)."""
        self._s.merge(
            CoverageAssessmentRow(
                claim_id=a.claim_id,
                verdict=a.verdict.value,
                confidence=a.confidence,
                rationale=a.rationale[:500],
                cited_clauses=json.dumps(
                    [
                        {"clause_id": c.clause_id, "section": c.section, "title": c.title, "excerpt": c.excerpt}
                        for c in a.cited_clauses
                    ]
                ),
                exclusions_triggered=json.dumps(list(a.exclusions_triggered)),
                evidence=json.dumps(list(a.evidence)),
                retrieved_clause_ids=json.dumps(list(a.retrieved_clause_ids)),
                guard_violations=json.dumps(list(a.guard_violations)),
                policy_type=a.policy_type,
                wording_version=a.wording_version[:32],
                ai_backend=a.ai_backend,
                prompt_version=a.prompt_version[:64],
                assessed_at=a.assessed_at,
            )
        )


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
        self.claims = SqlClaimRepository(session)
        self.coverage = SqlCoverageRepository(session)
        self.documents = SqlDocumentFactRepository(session)
        self.decisions = SqlDecisionRepository(session)
        self.processed_events = SqlProcessedEventRepository(session)


def _money(value: object) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))
