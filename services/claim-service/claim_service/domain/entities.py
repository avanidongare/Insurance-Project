"""Claim aggregate and lifecycle (context/insurance-domain.md, CLM-BR-09..12)."""

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from claim_service.domain import errors


class ClaimStatus(StrEnum):
    SUBMITTED = "SUBMITTED"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CLOSED = "CLOSED"


class FraudReviewOutcome(StrEnum):
    CLEARED = "CLEARED"
    CONFIRMED_FRAUD = "CONFIRMED_FRAUD"


ALLOWED_TRANSITIONS: dict[ClaimStatus, frozenset[ClaimStatus]] = {
    ClaimStatus.SUBMITTED: frozenset({ClaimStatus.IN_REVIEW}),
    ClaimStatus.IN_REVIEW: frozenset({ClaimStatus.APPROVED, ClaimStatus.REJECTED}),
    ClaimStatus.APPROVED: frozenset({ClaimStatus.CLOSED}),
    ClaimStatus.REJECTED: frozenset({ClaimStatus.CLOSED}),
    ClaimStatus.CLOSED: frozenset(),
}
OPEN_STATUSES = frozenset({ClaimStatus.SUBMITTED, ClaimStatus.IN_REVIEW, ClaimStatus.APPROVED})


def new_id() -> str:
    return str(uuid.uuid4())


def new_claim_number(today: date) -> str:
    return f"CLM-{today.year}-{secrets.token_hex(4).upper()}"


@dataclass(frozen=True, slots=True)
class Classification:
    """Advisory AI output (CLM-BR-13)."""

    category: str
    severity: str
    confidence: float
    rationale: str
    prompt_version: str
    fir_recommended: bool


class CoverageVerdict(StrEnum):
    LIKELY_COVERED = "LIKELY_COVERED"
    LIKELY_NOT_COVERED = "LIKELY_NOT_COVERED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


@dataclass(frozen=True, slots=True)
class CitedClause:
    clause_id: str
    section: str
    title: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class CoverageAssessment:
    """Advisory, clause-cited coverage verdict (CLM-BR-21..25). Never part of the claim's lifecycle state."""

    claim_id: str
    verdict: CoverageVerdict
    confidence: float
    rationale: str
    cited_clauses: tuple[CitedClause, ...]
    exclusions_triggered: tuple[str, ...]
    evidence: tuple[str, ...]
    retrieved_clause_ids: tuple[str, ...]
    policy_type: str
    wording_version: str
    ai_backend: str
    prompt_version: str
    guard_violations: tuple[str, ...]
    assessed_at: datetime


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    claim_id: str
    from_status: ClaimStatus | None
    to_status: ClaimStatus
    actor_id: str
    occurred_at: datetime
    reason: str | None = None


@dataclass(slots=True)
class Claim:
    id: str
    claim_number: str
    customer_id: str
    policy_id: str
    policy_number: str
    policy_type: str
    policy_start_date: date
    policy_end_date: date
    sum_insured: Decimal
    vehicle_registration: str
    incident_date: date
    incident_time: str | None
    incident_location: str
    description: str
    claim_amount: Decimal
    fir_number: str | None
    has_witness: bool
    reported_date: date
    late_reported: bool
    prior_claims_12m: int
    fir_required: bool
    fraud_review_required: bool
    created_at: datetime
    updated_at: datetime
    status: ClaimStatus = ClaimStatus.SUBMITTED
    classification: Classification | None = None
    approved_amount: Decimal | None = None
    fir_document_received: bool = False
    fraud_risk_score: int | None = None
    fraud_risk_level: str | None = None
    fraud_flags: list[str] = field(default_factory=list)
    fraud_assessed_at: datetime | None = None
    fraud_review_outcome: FraudReviewOutcome | None = None
    fraud_assessment_version: int | None = None  # latest assessment_version received (v1.2)
    fraud_reviewed_version: int | None = None  # assessment_version the latest review applies to (v1.2)
    fraud_confirmed: bool = False  # any CONFIRMED_FRAUD ever received — final (v1.2)
    policy_cancelled: bool = False
    adjuster_id: str | None = None
    rejection_reason: str | None = None
    settlement_reference: str | None = None
    closed_at: datetime | None = None
    version: int = 1
    pending_history: list[HistoryEntry] = field(default_factory=list)

    # ------------------------------------------------------------------ lifecycle
    def record_submission(self, actor_id: str) -> None:
        self.pending_history.append(HistoryEntry(self.id, None, ClaimStatus.SUBMITTED, actor_id, self.created_at))

    def transition(
        self,
        target: ClaimStatus,
        actor_id: str,
        now: datetime,
        *,
        reason: str | None = None,
        approved_amount: Decimal | None = None,
        settlement_reference: str | None = None,
    ) -> ClaimStatus:
        """CLM-BR-09..12. Returns the previous status."""
        if target not in ALLOWED_TRANSITIONS[self.status]:
            raise errors.InvalidStateTransition(self.status.value, target.value)
        if target is ClaimStatus.IN_REVIEW:
            self.adjuster_id = actor_id
        elif target is ClaimStatus.APPROVED:
            self.approved_amount = self._check_approval(approved_amount)
        elif target is ClaimStatus.REJECTED:
            reason = (reason or "").strip()
            if not 5 <= len(reason) <= 500:
                raise errors.rejection_reason_required()
            self.rejection_reason = reason
        elif target is ClaimStatus.CLOSED:
            if self.status is ClaimStatus.APPROVED:
                ref = (settlement_reference or "").strip()
                if not 3 <= len(ref) <= 50:
                    raise errors.settlement_reference_required()
                self.settlement_reference = ref
            self.closed_at = now
        previous = self.status
        self.pending_history.append(HistoryEntry(self.id, previous, target, actor_id, now, reason or None))
        self.status = target
        self.version += 1
        self.updated_at = now
        return previous

    def _check_approval(self, approved_amount: Decimal | None) -> Decimal:
        """CLM-BR-10, in spec order."""
        if self.fir_required and not self.fir_document_received:
            raise errors.fir_document_required()  # BR-02
        if self.fraud_assessed_at is None:
            raise errors.fraud_assessment_pending()
        if self.fraud_confirmed:
            raise errors.fraud_confirmed()  # final, whatever came later (v1.2)
        if self.fraud_review_required and not self._cleared_for_latest_assessment():  # BR-04
            raise errors.fraud_review_pending()
        amount = self.claim_amount if approved_amount is None else approved_amount
        if not Decimal("0") < amount <= self.claim_amount:
            raise errors.invalid_approved_amount()
        return amount

    def _cleared_for_latest_assessment(self) -> bool:
        """v1.2: a CLEARED review only counts for the newest assessment version (new evidence needs a new review)."""
        latest = self.fraud_assessment_version or 1
        return (
            self.fraud_review_outcome is FraudReviewOutcome.CLEARED
            and self.fraud_reviewed_version is not None
            and self.fraud_reviewed_version >= latest
        )

    # ------------------------------------------------------------------ facts from other services
    def record_fraud_assessment(
        self,
        score: int,
        level: str,
        flags: list[str],
        requires_manual_review: bool,
        at: datetime,
        assessment_version: int = 1,
    ) -> bool:
        """CLM-BR-08: review requirement can be raised, never cleared. Stale versions are ignored (v1.2)."""
        if self.fraud_assessment_version is not None and assessment_version < self.fraud_assessment_version:
            return False
        self.fraud_risk_score = score
        self.fraud_risk_level = level
        self.fraud_flags = sorted(set(flags))
        self.fraud_assessed_at = at
        self.fraud_assessment_version = assessment_version
        self.fraud_review_required = self.fraud_review_required or requires_manual_review
        self.version += 1
        self.updated_at = at
        return True

    def record_fraud_review(self, outcome: FraudReviewOutcome, at: datetime, assessment_version: int = 1) -> None:
        self.fraud_review_outcome = outcome
        self.fraud_reviewed_version = assessment_version
        self.fraud_confirmed = self.fraud_confirmed or outcome is FraudReviewOutcome.CONFIRMED_FRAUD
        self.version += 1
        self.updated_at = at

    def record_fir_document(self, at: datetime) -> None:
        self.fir_document_received = True
        self.version += 1
        self.updated_at = at

    def mark_policy_cancelled(self, at: datetime) -> bool:
        if self.status not in OPEN_STATUSES or self.policy_cancelled:
            return False
        self.policy_cancelled = True
        self.version += 1
        self.updated_at = at
        return True
