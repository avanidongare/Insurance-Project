"""Unit tests for the claim aggregate and submission rules (test-scenarios #1-#5)."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from claim_service.domain import errors
from claim_service.domain.entities import ALLOWED_TRANSITIONS, Claim, ClaimStatus, FraudReviewOutcome
from claim_service.domain.rules import PolicySnapshot, fir_required, is_late_reported, validate_submission
from insurance_shared.errors import BusinessRuleViolation

NOW = datetime(2026, 6, 15, 6, 0, tzinfo=UTC)
TODAY = date(2026, 6, 15)
POLICY = PolicySnapshot(
    "p1",
    "POL-2026-00000001",
    "c1",
    "ACTIVE",
    "COMPREHENSIVE",
    date(2026, 1, 1),
    date(2026, 12, 31),
    Decimal("500000.00"),
    "MH12AB1234",
)


def _claim(amount: str = "75000.00", status: ClaimStatus = ClaimStatus.IN_REVIEW, **kw: object) -> Claim:
    values: dict = {
        "id": "k1",
        "claim_number": "CLM-2026-00000001",
        "customer_id": "c1",
        "policy_id": "p1",
        "policy_number": "POL-2026-00000001",
        "policy_type": "COMPREHENSIVE",
        "policy_start_date": date(2026, 1, 1),
        "policy_end_date": date(2026, 12, 31),
        "sum_insured": Decimal("500000.00"),
        "vehicle_registration": "MH12AB1234",
        "incident_date": date(2026, 6, 1),
        "incident_time": None,
        "incident_location": "Pune",
        "description": "x" * 20,
        "claim_amount": Decimal(amount),
        "fir_number": "FIR/1",
        "has_witness": False,
        "reported_date": TODAY,
        "late_reported": False,
        "prior_claims_12m": 0,
        "fir_required": fir_required(Decimal(amount)),
        "fraud_review_required": False,
        "created_at": NOW,
        "updated_at": NOW,
        "status": status,
    }
    values.update(kw)
    return Claim(**values)


def _error_type(exc: pytest.ExceptionInfo) -> str:
    return exc.value.error_type


@pytest.mark.parametrize("source", list(ClaimStatus))
@pytest.mark.parametrize("target", [s for s in ClaimStatus if s is not ClaimStatus.SUBMITTED])
def test_transition_matrix(source: ClaimStatus, target: ClaimStatus) -> None:
    """CLM-BR-09: only the spec'd edges are allowed (guards satisfied so only the edge matters)."""
    claim = _claim(status=source, fir_document_received=True, fraud_assessed_at=NOW)
    kwargs = {"reason": "documents forged", "settlement_reference": "NEFT-123"}
    if target in ALLOWED_TRANSITIONS[source]:
        assert claim.transition(target, "adj", NOW, **kwargs) is source
        assert claim.status is target
    else:
        with pytest.raises(errors.InvalidStateTransition):
            claim.transition(target, "adj", NOW, **kwargs)
        assert claim.status is source


def test_approval_guards() -> None:
    """CLM-BR-10 in spec order (BR-02, then fraud assessment, then BR-04 review, then amount)."""
    claim = _claim(fraud_review_required=True)
    with pytest.raises(BusinessRuleViolation) as exc:
        claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert _error_type(exc) == "fir_document_required"

    claim.record_fir_document(NOW)
    with pytest.raises(BusinessRuleViolation) as exc:
        claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert _error_type(exc) == "fraud_assessment_pending"

    claim.record_fraud_assessment(85, "HIGH", ["EARLY_CLAIM"], False, NOW)
    assert claim.fraud_review_required  # never cleared by a later assessment
    with pytest.raises(BusinessRuleViolation) as exc:
        claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert _error_type(exc) == "fraud_review_pending"

    claim.record_fraud_review(FraudReviewOutcome.CLEARED, NOW)
    for bad in (Decimal("0"), Decimal("-1"), Decimal("75000.01")):
        with pytest.raises(BusinessRuleViolation) as exc:
            claim.transition(ClaimStatus.APPROVED, "adj", NOW, approved_amount=bad)
        assert _error_type(exc) == "invalid_approved_amount"
    claim.transition(ClaimStatus.APPROVED, "adj", NOW, approved_amount=Decimal("70000.00"))
    assert claim.approved_amount == Decimal("70000.00")


def test_confirmed_fraud_is_final() -> None:
    """v1.2: CONFIRMED_FRAUD blocks approval permanently, even after a later CLEARED."""
    claim = _claim(fraud_review_required=True, fir_document_received=True)
    claim.record_fraud_assessment(80, "HIGH", ["EARLY_CLAIM"], True, NOW)
    claim.record_fraud_review(FraudReviewOutcome.CONFIRMED_FRAUD, NOW)
    claim.record_fraud_review(FraudReviewOutcome.CLEARED, NOW)
    with pytest.raises(BusinessRuleViolation) as exc:
        claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert _error_type(exc) == "fraud_confirmed"


def test_review_must_match_latest_assessment_version() -> None:
    """v1.2 / AC-CLM-21: new evidence (assessment v2) re-opens a CLEARED review; stale versions are ignored."""
    claim = _claim(fraud_review_required=True, fir_document_received=True)
    assert claim.record_fraud_assessment(75, "HIGH", ["EARLY_CLAIM"], True, NOW, assessment_version=1)
    claim.record_fraud_review(FraudReviewOutcome.CLEARED, NOW, assessment_version=1)
    assert claim.record_fraud_assessment(100, "HIGH", ["DUPLICATE_DOCUMENT"], True, NOW, assessment_version=2)
    with pytest.raises(BusinessRuleViolation) as exc:
        claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert _error_type(exc) == "fraud_review_pending"

    assert claim.record_fraud_assessment(75, "HIGH", ["EARLY_CLAIM"], True, NOW, assessment_version=1) is False
    assert (claim.fraud_assessment_version, claim.fraud_risk_score) == (2, 100)  # stale v1 ignored

    claim.record_fraud_review(FraudReviewOutcome.CLEARED, NOW, assessment_version=2)
    claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert claim.status is ClaimStatus.APPROVED


def test_small_claim_needs_no_fir_document() -> None:
    claim = _claim(amount="50000.00", fraud_assessed_at=NOW)
    claim.transition(ClaimStatus.APPROVED, "adj", NOW)
    assert claim.approved_amount == Decimal("50000.00")


def test_reject_and_close_guards() -> None:
    """CLM-BR-11, CLM-BR-12."""
    claim = _claim()
    for bad in (None, "", "no", "    ok  ", "x" * 501):
        with pytest.raises(BusinessRuleViolation) as exc:
            claim.transition(ClaimStatus.REJECTED, "adj", NOW, reason=bad)
        assert _error_type(exc) == "rejection_reason_required"
    claim.transition(ClaimStatus.REJECTED, "adj", NOW, reason="  vehicle not covered  ")
    assert claim.rejection_reason == "vehicle not covered"
    claim.transition(ClaimStatus.CLOSED, "adj", NOW)
    assert claim.closed_at == NOW

    approved = _claim(status=ClaimStatus.APPROVED)
    with pytest.raises(BusinessRuleViolation) as exc:
        approved.transition(ClaimStatus.CLOSED, "adj", NOW, settlement_reference="  ")
    assert _error_type(exc) == "settlement_reference_required"
    approved.transition(ClaimStatus.CLOSED, "adj", NOW, settlement_reference="NEFT-2026-0001")
    assert [h.to_status for h in approved.pending_history] == [ClaimStatus.CLOSED]


def test_fir_threshold() -> None:
    """BR-02: strictly above ₹50,000."""
    assert fir_required(Decimal("50000.00")) is False
    assert fir_required(Decimal("50000.01")) is True


def test_submission_rules() -> None:
    """CLM-BR-01, 03..06 in spec order."""

    def check(policy=POLICY, claimant="c1", incident=date(2026, 6, 1), amount="1000.00", fir=None):  # type: ignore[no-untyped-def]
        return validate_submission(
            policy, claimant_id=claimant, incident_date=incident, amount=Decimal(amount), fir_number=fir, today=TODAY
        )

    assert check() is POLICY
    with pytest.raises(errors.PolicyNotFound):
        check(policy=None)
    with pytest.raises(errors.PolicyNotFound):
        check(claimant="someone-else")
    for status in ("EXPIRED", "CANCELLED"):
        with pytest.raises(BusinessRuleViolation, match="ACTIVE"):
            check(policy=replace(POLICY, status=status))
    cases = [
        ({"incident": date(2026, 6, 16)}, "incident_date_in_future"),
        ({"incident": date(2025, 12, 31)}, "incident_outside_policy_period"),
        ({"amount": "500000.01", "fir": "F/1"}, "claim_exceeds_sum_insured"),
        ({"amount": "50000.01"}, "fir_required"),
    ]
    for kwargs, expected in cases:
        with pytest.raises(BusinessRuleViolation) as exc:
            check(**kwargs)
        assert _error_type(exc) == expected
    assert check(amount="500000.00", fir="F/1") is POLICY
    assert check(incident=TODAY) is POLICY


def test_late_reporting_boundary() -> None:
    """BR-07: 30 days is on time, 31 is late."""
    assert is_late_reported(date(2026, 5, 16), TODAY) is False
    assert is_late_reported(date(2026, 5, 15), TODAY) is True
