"""Assessment aggregate and review state machine (FRD-BR-05..07)."""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from fraud_service.domain.errors import ReviewAlreadyCompleted
from insurance_shared.errors import ValidationFailed


class ReviewStatus(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"


class ReviewOutcome(StrEnum):
    CLEARED = "CLEARED"
    CONFIRMED_FRAUD = "CONFIRMED_FRAUD"


class Trigger(StrEnum):
    CLAIM_SUBMITTED = "CLAIM_SUBMITTED"
    DUPLICATE_DOCUMENT = "DUPLICATE_DOCUMENT"


@dataclass(frozen=True, slots=True)
class ClaimFacts:
    """Trusted facts from claim.submitted (FRD-BR-02). The description is untrusted text."""

    claim_id: str
    claim_number: str
    customer_id: str
    amount: Decimal
    sum_insured: Decimal
    policy_start_date: date
    incident_date: date
    reported_date: date
    incident_time: str | None
    prior_claims_12m: int
    fir_number: str | None
    has_witness: bool
    description: str
    category: str | None

    @classmethod
    def from_event(cls, d: dict[str, Any]) -> "ClaimFacts":
        try:
            return cls(
                claim_id=str(d["claim_id"]),
                claim_number=str(d["claim_number"]),
                customer_id=str(d["customer_id"]),
                amount=Decimal(str(d["amount"])),
                sum_insured=Decimal(str(d["sum_insured"])),
                policy_start_date=date.fromisoformat(d["policy_start_date"]),
                incident_date=date.fromisoformat(d["incident_date"]),
                reported_date=date.fromisoformat(d["reported_date"]),
                incident_time=d.get("incident_time"),
                prior_claims_12m=int(d.get("prior_claims_12m", 0)),
                fir_number=d.get("fir_number"),
                has_witness=bool(d.get("has_witness", False)),
                description=str(d["description"]),
                category=d.get("category"),
            )
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ValidationFailed(f"claim.submitted payload is missing or invalid: {exc}") from exc

    def to_json(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id, "claim_number": self.claim_number, "customer_id": self.customer_id,
            "amount": f"{self.amount:.2f}", "sum_insured": f"{self.sum_insured:.2f}",
            "policy_start_date": self.policy_start_date.isoformat(), "incident_date": self.incident_date.isoformat(),
            "reported_date": self.reported_date.isoformat(), "incident_time": self.incident_time,
            "prior_claims_12m": self.prior_claims_12m, "fir_number": self.fir_number, "has_witness": self.has_witness,
            "description": self.description, "category": self.category,
        }  # fmt: skip


@dataclass(frozen=True, slots=True)
class Flag:
    code: str
    weight: int
    reason: str


@dataclass(frozen=True, slots=True)
class AssessmentResult:
    """Output of the Fraud Detection Agent port."""

    risk_score: int
    risk_level: str
    flags: list[Flag]
    requires_manual_review: bool
    rationale: str
    backend: str
    prompt_version: str
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    guard_violations: list[str] = field(default_factory=list)

    def same_outcome_as(self, other: "Assessment") -> bool:
        return (
            self.risk_score == other.risk_score
            and sorted(f.code for f in self.flags) == sorted(f.code for f in other.flags)
            and self.requires_manual_review == other.requires_manual_review
        )


@dataclass(frozen=True, slots=True)
class AssessmentVersion:
    claim_id: str
    assessment_version: int
    trigger: Trigger
    result: AssessmentResult
    assessed_at: datetime


@dataclass(slots=True)
class Assessment:
    claim_id: str
    claim_number: str
    customer_id: str
    facts: ClaimFacts
    created_at: datetime
    updated_at: datetime
    assessment_version: int = 0
    risk_score: int = 0
    risk_level: str = "LOW"
    flags: list[Flag] = field(default_factory=list)
    requires_manual_review: bool = False
    rationale: str = ""
    backend: str = ""
    prompt_version: str = ""
    duplicate_document: bool = False
    review_status: ReviewStatus = ReviewStatus.NOT_REQUIRED
    review_outcome: ReviewOutcome | None = None
    reviewed_by: str | None = None
    review_notes: str | None = None
    reviewed_at: datetime | None = None
    reviewed_version: int | None = None
    row_version: int = 1
    pending_versions: list[AssessmentVersion] = field(default_factory=list)

    def apply(self, result: AssessmentResult, trigger: Trigger, now: datetime) -> None:
        """Record a new assessment version and update the review status (FRD-BR-06)."""
        self.assessment_version += 1
        self.risk_score = result.risk_score
        self.risk_level = result.risk_level
        self.flags = list(result.flags)
        self.requires_manual_review = result.requires_manual_review
        self.rationale = result.rationale
        self.backend = result.backend
        self.prompt_version = result.prompt_version
        if self.review_outcome is ReviewOutcome.CONFIRMED_FRAUD:
            self.review_status = ReviewStatus.COMPLETED  # final — never re-opened
        elif result.requires_manual_review:
            self.review_status = ReviewStatus.PENDING  # new evidence needs a new human decision
        elif self.review_status is not ReviewStatus.COMPLETED:
            self.review_status = ReviewStatus.NOT_REQUIRED
        self.pending_versions.append(AssessmentVersion(self.claim_id, self.assessment_version, trigger, result, now))
        self.row_version += 1
        self.updated_at = now

    def mark_duplicate_document(self, now: datetime) -> bool:
        """FRD-BR-05: returns False if duplicate evidence was already taken into account."""
        if self.duplicate_document:
            return False
        self.duplicate_document = True
        self.row_version += 1
        self.updated_at = now
        return True

    def record_review(self, outcome: ReviewOutcome, notes: str, reviewer_id: str, now: datetime) -> None:
        """FRD-BR-07."""
        if self.review_outcome is ReviewOutcome.CONFIRMED_FRAUD or (
            self.review_status is ReviewStatus.COMPLETED and self.reviewed_version == self.assessment_version
        ):
            raise ReviewAlreadyCompleted()
        self.review_outcome = outcome
        self.review_notes = notes
        self.reviewed_by = reviewer_id
        self.reviewed_at = now
        self.reviewed_version = self.assessment_version
        self.review_status = ReviewStatus.COMPLETED
        self.row_version += 1
        self.updated_at = now
