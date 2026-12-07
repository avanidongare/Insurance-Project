"""Pure submission rules (CLM-BR-01, 03..06)."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from claim_service.domain import errors

FIR_AMOUNT_THRESHOLD = Decimal("50000.00")  # BR-02 — fixed business rule, not configuration
LATE_REPORT_DAYS = 30  # BR-07


@dataclass(frozen=True, slots=True)
class PolicySnapshot:
    """What claim-service needs from policy-service at submission time."""

    policy_id: str
    policy_number: str
    customer_id: str
    status: str
    policy_type: str
    start_date: date
    end_date: date
    sum_insured: Decimal
    vehicle_registration: str


def fir_required(amount: Decimal) -> bool:
    """BR-02: strictly above ₹50,000."""
    return amount > FIR_AMOUNT_THRESHOLD


def is_late_reported(incident_date: date, reported_date: date) -> bool:
    """BR-07: accepted but flagged when reported more than 30 days after the incident."""
    return reported_date - incident_date > timedelta(days=LATE_REPORT_DAYS)


def validate_submission(
    policy: PolicySnapshot | None,
    *,
    claimant_id: str,
    incident_date: date,
    amount: Decimal,
    fir_number: str | None,
    today: date,
) -> PolicySnapshot:
    """Checks in spec order; returns the (non-null) policy snapshot."""
    if policy is None or policy.customer_id != claimant_id:
        raise errors.PolicyNotFound()  # IDOR: other customers' policies look missing
    if policy.status != "ACTIVE":
        raise errors.policy_not_active()  # BR-01
    if incident_date > today:
        raise errors.incident_date_in_future()
    if not policy.start_date <= incident_date <= policy.end_date:
        raise errors.incident_outside_policy_period()  # BR-06
    if amount > policy.sum_insured:
        raise errors.claim_exceeds_sum_insured(policy.sum_insured)  # BR-05
    if fir_required(amount) and not fir_number:
        raise errors.fir_required()  # BR-02
    return policy


@dataclass(frozen=True, slots=True)
class CoverSummary:
    """CLM-BR-38: what is left of a policy's sum insured in its current term."""

    policy_id: str
    sum_insured: Decimal
    approved_amount: Decimal
    pending_amount: Decimal
    term_start: date
    term_end: date

    @property
    def available_cover(self) -> Decimal:
        return max(Decimal("0.00"), self.sum_insured - self.approved_amount - self.pending_amount)


def cover_summary(policy: PolicySnapshot, approved: Decimal, pending: Decimal) -> CoverSummary:
    return CoverSummary(
        policy_id=policy.policy_id,
        sum_insured=policy.sum_insured,
        approved_amount=approved,
        pending_amount=pending,
        term_start=policy.start_date,
        term_end=policy.end_date,
    )


def check_available_cover(amount: Decimal, summary: CoverSummary) -> None:
    """CLM-BR-38: deterministic, never an AI judgement."""
    if amount > summary.available_cover:
        raise errors.claim_exceeds_available_cover(summary.available_cover)
