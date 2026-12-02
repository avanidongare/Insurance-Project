"""Request/response models — specs/api-spec.md."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from fraud_service.application.services import AssessmentView


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["CLEARED", "CONFIRMED_FRAUD"]
    notes: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]


class FlagOut(BaseModel):
    code: str
    weight: int
    reason: str


class ReviewOut(BaseModel):
    outcome: str
    reviewer_id: str
    notes: str
    reviewed_at: datetime
    assessment_version: int


class VersionOut(BaseModel):
    assessment_version: int
    trigger: str
    risk_score: int
    risk_level: str
    flags: list[str]
    requires_manual_review: bool
    backend: str
    assessed_at: datetime


class AssessmentResponse(BaseModel):
    claim_id: str
    claim_number: str
    customer_id: str
    assessment_version: int
    risk_score: int
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    flags: list[FlagOut]
    requires_manual_review: bool
    rationale: str
    backend: str
    prompt_version: str
    review_status: Literal["NOT_REQUIRED", "PENDING", "COMPLETED"]
    review: ReviewOut | None
    versions: list[VersionOut]
    assessed_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: AssessmentView) -> "AssessmentResponse":
        a = view.assessment
        review = None
        if a.review_outcome is not None:
            review = ReviewOut(
                outcome=a.review_outcome.value,
                reviewer_id=a.reviewed_by or "",
                notes=a.review_notes or "",
                reviewed_at=a.reviewed_at,
                assessment_version=a.reviewed_version or 0,  # type: ignore[arg-type]
            )
        return cls(
            claim_id=a.claim_id,
            claim_number=a.claim_number,
            customer_id=a.customer_id,
            assessment_version=a.assessment_version,
            risk_score=a.risk_score,
            risk_level=a.risk_level,  # type: ignore[arg-type]
            flags=[FlagOut(code=f.code, weight=f.weight, reason=f.reason) for f in a.flags],
            requires_manual_review=a.requires_manual_review,
            rationale=a.rationale,
            backend=a.backend,
            prompt_version=a.prompt_version,
            review_status=a.review_status.value,  # type: ignore[arg-type]
            review=review,
            versions=[
                VersionOut(
                    assessment_version=v.assessment_version,
                    trigger=v.trigger.value,
                    risk_score=v.result.risk_score,
                    risk_level=v.result.risk_level,
                    flags=sorted(f.code for f in v.result.flags),
                    requires_manual_review=v.result.requires_manual_review,
                    backend=v.result.backend,
                    assessed_at=v.assessed_at,
                )
                for v in view.versions
            ],
            assessed_at=a.created_at,
            updated_at=a.updated_at,
        )


class AssessmentPage(BaseModel):
    items: list[AssessmentResponse]
    total: int
    limit: int
    offset: int


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


class HealthResponse(BaseModel):
    status: str
    service: str | None = None
