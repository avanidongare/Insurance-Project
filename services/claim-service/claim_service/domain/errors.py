from decimal import Decimal

from insurance_shared.errors import BusinessRuleViolation, Conflict, Forbidden, NotFound, ServiceUnavailable


def _rule(error_type: str, message: str) -> BusinessRuleViolation:
    return BusinessRuleViolation(message, error_type=error_type)


class ClaimNotFound(NotFound):
    error_type = "claim_not_found"

    def __init__(self) -> None:
        super().__init__("Claim not found.")


class PolicyNotFound(NotFound):
    error_type = "policy_not_found"

    def __init__(self) -> None:
        super().__init__("Policy not found.")


class PolicyServiceUnavailable(ServiceUnavailable):
    error_type = "policy_service_unavailable"

    def __init__(self) -> None:
        super().__init__("The policy service is unavailable; please retry shortly.")


class CoverageNotAssessed(NotFound):
    error_type = "coverage_not_assessed"

    def __init__(self) -> None:
        super().__init__("No coverage assessment has been recorded for this claim yet.")


class CoverageCheckUnavailable(ServiceUnavailable):
    error_type = "coverage_check_unavailable"

    def __init__(self) -> None:
        super().__init__("The coverage check is unavailable; please retry shortly.")


class CustomerServiceUnavailable(ServiceUnavailable):
    error_type = "customer_service_unavailable"

    def __init__(self) -> None:
        super().__init__("The customer service is unavailable.")


class DecisionNotRecommended(NotFound):
    error_type = "decision_not_recommended"

    def __init__(self) -> None:
        super().__init__("No decision recommendation has been recorded for this claim yet.")


class DecisionNotApplicable(Conflict):
    error_type = "decision_not_applicable"

    def __init__(self, status: str) -> None:
        super().__init__(f"A decision recommendation is only available for claims IN_REVIEW (this claim is {status}).")


class DecisionRecommendationUnavailable(ServiceUnavailable):
    error_type = "decision_recommendation_unavailable"

    def __init__(self) -> None:
        super().__init__("The decision recommendation is unavailable; please retry shortly.")


class SupportUnavailable(ServiceUnavailable):
    """CLM-BR-43: SUPPORT_AI_BACKEND=off."""

    error_type = "support_unavailable"

    def __init__(self) -> None:
        super().__init__("The customer support assistant is unavailable.")


class DuplicateClaim(Conflict):
    error_type = "duplicate_claim"

    def __init__(self) -> None:
        super().__init__("An open claim already exists for this policy and incident date.")


class InvalidStateTransition(Conflict):
    error_type = "invalid_state_transition"

    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"Cannot move a claim from {current} to {target}.")


# Business-rule violations (422) — one factory per spec'd error type keeps the catalogue in one place.
def policy_not_active() -> BusinessRuleViolation:
    return _rule("policy_not_active", "Claims can only be submitted against an ACTIVE policy.")  # BR-01


def fir_required() -> BusinessRuleViolation:
    return _rule("fir_required", "Claims above ₹50,000 require an FIR number.")  # BR-02


def fir_document_required() -> BusinessRuleViolation:
    return _rule("fir_document_required", "A valid FIR document is required before approving this claim.")  # BR-02


def _inr(amount: Decimal) -> str:
    """Indian digit grouping: 100000.5 -> "1,00,000.50"."""
    whole, frac = f"{amount:.2f}".split(".")
    sign, whole = ("-", whole[1:]) if whole.startswith("-") else ("", whole)
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return sign + ",".join([*groups, tail]) + "." + frac


def _amount_error(error_type: str, message: str, **ctx: str) -> BusinessRuleViolation:
    """A rule violation on ``claim_amount`` with a field-level error, so the claim form can mark the field."""
    error: dict = {"loc": ["body", "claim_amount"], "type": error_type, "msg": message}
    if ctx:
        error["ctx"] = ctx
    return BusinessRuleViolation(message, error_type=error_type, errors=[error])


def claim_exceeds_sum_insured(sum_insured: Decimal | None = None) -> BusinessRuleViolation:
    message = "The claim amount exceeds the policy sum insured."  # BR-05
    if sum_insured is None:
        return _amount_error("claim_exceeds_sum_insured", message)
    return _amount_error("claim_exceeds_sum_insured", message, sum_insured=f"{sum_insured:.2f}")


def claim_exceeds_available_cover(available: Decimal) -> BusinessRuleViolation:
    """CLM-BR-38."""
    return _amount_error(
        "claim_exceeds_available_cover",
        f"You can claim up to \u20b9{_inr(available)} on this policy.",
        available_cover=f"{available:.2f}",
    )


def incident_date_in_future() -> BusinessRuleViolation:
    return _rule("incident_date_in_future", "The incident date cannot be in the future.")


def incident_outside_policy_period() -> BusinessRuleViolation:
    return _rule("incident_outside_policy_period", "The incident date is outside the policy period.")  # BR-06


def fraud_assessment_pending() -> BusinessRuleViolation:
    return _rule("fraud_assessment_pending", "The fraud assessment for this claim has not been received yet.")


def fraud_review_pending() -> BusinessRuleViolation:
    return _rule("fraud_review_pending", "A completed fraud review is required before approval.")  # BR-04


def fraud_confirmed() -> BusinessRuleViolation:
    return _rule("fraud_confirmed", "Fraud was confirmed for this claim; it cannot be approved.")


def invalid_approved_amount() -> BusinessRuleViolation:
    return _rule("invalid_approved_amount", "approved_amount must be greater than 0 and not exceed the claim amount.")


def rejection_reason_required() -> BusinessRuleViolation:
    return _rule("rejection_reason_required", "A rejection reason of 5-500 characters is required.")  # BR-08


def settlement_reference_required() -> BusinessRuleViolation:
    return _rule("settlement_reference_required", "A settlement reference is required to close an approved claim.")


class KycRequired(Forbidden):
    """CLM-BR-37."""

    error_type = "kyc_required"

    def __init__(self) -> None:
        super().__init__("Complete your KYC before making a claim.")
