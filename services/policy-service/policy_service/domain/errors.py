from insurance_shared.errors import BusinessRuleViolation, Conflict, Forbidden, NotFound, ServiceUnavailable


class QuoteNotFound(NotFound):
    error_type = "quote_not_found"

    def __init__(self) -> None:
        super().__init__("Quote not found.")


class PolicyNotFound(NotFound):
    error_type = "policy_not_found"

    def __init__(self) -> None:
        super().__init__("Policy not found.")


class QuoteAlreadyUsed(Conflict):
    error_type = "quote_already_used"

    def __init__(self) -> None:
        super().__init__("This quote has already been used to purchase a policy.")


class QuoteExpired(BusinessRuleViolation):
    error_type = "quote_expired"

    def __init__(self) -> None:
        super().__init__("This quote has expired; request a new quote.")


class InvalidStartDate(BusinessRuleViolation):
    error_type = "invalid_start_date"

    def __init__(self, max_delay_days: int) -> None:
        super().__init__(f"start_date must be between today and {max_delay_days} days from today.")


class VehicleAlreadyInsured(Conflict):
    error_type = "vehicle_already_insured"

    def __init__(self) -> None:
        super().__init__("This vehicle already has an active policy.")


class VehicleTooOldForComprehensive(BusinessRuleViolation):
    error_type = "vehicle_too_old_for_comprehensive"

    def __init__(self, max_age: int) -> None:
        super().__init__(f"Comprehensive cover is not available for vehicles older than {max_age} years.")


class CustomerDeactivated(Forbidden):
    error_type = "customer_deactivated"

    def __init__(self) -> None:
        super().__init__("The customer account is deactivated.")


class KycRequired(Forbidden):
    """POL-BR-27."""

    error_type = "kyc_required"

    def __init__(self) -> None:
        super().__init__("Complete your KYC before buying or renewing a policy.")


class CustomerServiceUnavailable(ServiceUnavailable):
    """POL-BR-27: the KYC check fails closed."""

    error_type = "customer_service_unavailable"

    def __init__(self) -> None:
        super().__init__("Customer verification is temporarily unavailable. Please try again shortly.")


class PolicyCancelledCannotRenew(Conflict):
    """BR-03."""

    error_type = "policy_cancelled_cannot_renew"

    def __init__(self) -> None:
        super().__init__("A cancelled policy cannot be renewed.")


class RenewalWindowNotOpen(BusinessRuleViolation):
    error_type = "renewal_window_not_open"

    def __init__(self, window_days: int) -> None:
        super().__init__(f"Renewal opens {window_days} days before the policy end date.")


class RenewalGracePeriodElapsed(BusinessRuleViolation):
    error_type = "renewal_grace_period_elapsed"

    def __init__(self, grace_days: int) -> None:
        super().__init__(f"The {grace_days}-day renewal grace period after expiry has elapsed.")


class PolicyAlreadyCancelled(Conflict):
    error_type = "policy_already_cancelled"

    def __init__(self) -> None:
        super().__init__("The policy is already cancelled.")


class InvalidStateTransition(Conflict):
    error_type = "invalid_state_transition"

    def __init__(self, current: str, action: str) -> None:
        super().__init__(f"Cannot {action} a policy in status {current}.")


class WordingUnavailable(ServiceUnavailable):
    """POL-BR-26: the wording source has not loaded, or has no wording for the requested policy type."""

    error_type = "wording_unavailable"

    def __init__(self, detail: str = "Policy wording is not available right now.") -> None:
        super().__init__(detail)


class AssistantDisabled(ServiceUnavailable):
    """POL-BR-35: ASSISTANT_ENABLED=false."""

    error_type = "assistant_disabled"

    def __init__(self) -> None:
        super().__init__("The policy assistant is not available right now.")
