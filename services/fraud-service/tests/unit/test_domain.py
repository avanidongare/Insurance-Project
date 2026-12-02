"""Unit tests: review state machine and claim facts (test-scenarios #1, #2)."""

from datetime import UTC, datetime

import pytest

from fraud_service.domain.entities import (
    Assessment,
    AssessmentResult,
    ClaimFacts,
    Flag,
    ReviewOutcome,
    ReviewStatus,
    Trigger,
)
from fraud_service.domain.errors import ReviewAlreadyCompleted
from insurance_shared.errors import ValidationFailed

NOW = datetime(2026, 9, 12, 6, 0, tzinfo=UTC)
FACTS = ClaimFacts.from_event(
    {
        "claim_id": "c1",
        "claim_number": "CLM-1",
        "customer_id": "u1",
        "amount": "150000.00",
        "sum_insured": "500000.00",
        "policy_start_date": "2024-01-01",
        "incident_date": "2026-09-01",
        "reported_date": "2026-09-02",
        "description": "Collided with a bus.",
        "category": None,
    }
)


def _result(score: int, review: bool, *codes: str) -> AssessmentResult:
    return AssessmentResult(
        score,
        "HIGH" if score >= 70 else "LOW",
        [Flag(c, 10, "r") for c in codes],
        review,
        "rationale",
        "rules",
        "fraud-detection-v1.0.0",
    )


def _assessment() -> Assessment:
    return Assessment("c1", "CLM-1", "u1", FACTS, NOW, NOW)


def test_review_state_machine() -> None:
    """FRD-BR-06/07."""
    a = _assessment()
    a.apply(_result(10, False), Trigger.CLAIM_SUBMITTED, NOW)
    assert (a.assessment_version, a.review_status) == (1, ReviewStatus.NOT_REQUIRED)

    a.apply(_result(40, True, "DUPLICATE_DOCUMENT"), Trigger.DUPLICATE_DOCUMENT, NOW)
    assert (a.assessment_version, a.review_status) == (2, ReviewStatus.PENDING)

    a.record_review(ReviewOutcome.CLEARED, "documents verified", "adj", NOW)
    assert (a.review_status, a.reviewed_version) == (ReviewStatus.COMPLETED, 2)
    with pytest.raises(ReviewAlreadyCompleted):
        a.record_review(ReviewOutcome.CLEARED, "again please", "adj", NOW)

    a.apply(_result(75, True, "DUPLICATE_DOCUMENT", "EARLY_CLAIM"), Trigger.DUPLICATE_DOCUMENT, NOW)
    assert a.review_status is ReviewStatus.PENDING  # new evidence re-opens a CLEARED review
    a.record_review(ReviewOutcome.CONFIRMED_FRAUD, "same FIR used on another claim", "adj", NOW)

    a.apply(_result(90, True, "X"), Trigger.DUPLICATE_DOCUMENT, NOW)
    assert (a.review_status, a.review_outcome) == (ReviewStatus.COMPLETED, ReviewOutcome.CONFIRMED_FRAUD)
    with pytest.raises(ReviewAlreadyCompleted):  # CONFIRMED_FRAUD is final
        a.record_review(ReviewOutcome.CLEARED, "trying to undo", "adj", NOW)
    assert [v.assessment_version for v in a.pending_versions] == [1, 2, 3, 4]


def test_review_allowed_when_not_required_and_clean_reassessment_keeps_completed() -> None:
    a = _assessment()
    a.apply(_result(10, False), Trigger.CLAIM_SUBMITTED, NOW)
    a.record_review(ReviewOutcome.CLEARED, "spot check fine", "adj", NOW)
    a.apply(_result(20, False, "LATE_REPORTING"), Trigger.DUPLICATE_DOCUMENT, NOW)
    assert a.review_status is ReviewStatus.COMPLETED


def test_claim_facts_from_event() -> None:
    """FRD-BR-02."""
    assert FACTS.category is None and str(FACTS.amount) == "150000.00"
    assert ClaimFacts.from_event(FACTS.to_json()) == FACTS  # round trip used for re-assessment
    for broken in ({}, {**FACTS.to_json(), "amount": "lots"}, {**FACTS.to_json(), "incident_date": "yesterday"}):
        with pytest.raises(ValidationFailed):
            ClaimFacts.from_event(broken)
