from insurance_shared.errors import (
    BadRequest,
    BusinessRuleViolation,
    Conflict,
    Forbidden,
    NotFound,
    TooManyRequests,
    Unauthorized,
)


class EmailAlreadyRegistered(Conflict):
    error_type = "email_already_registered"

    def __init__(self) -> None:
        super().__init__("An account with this email already exists.")


class UnderageCustomer(BusinessRuleViolation):
    error_type = "underage_customer"

    def __init__(self, minimum_age: int) -> None:
        super().__init__(f"Customers must be at least {minimum_age} years old.")


class InvalidCredentials(Unauthorized):
    error_type = "invalid_credentials"

    def __init__(self) -> None:
        # CUS-BR-09: one message for every login failure (no account enumeration).
        super().__init__("Invalid email or password.")


class AccountDeactivated(Forbidden):
    error_type = "account_deactivated"

    def __init__(self) -> None:
        super().__init__("This account has been deactivated.")


class CustomerNotFound(NotFound):
    error_type = "customer_not_found"

    def __init__(self) -> None:
        super().__init__("Customer not found.")


class AccountAlreadyDeactivated(Conflict):
    error_type = "account_already_deactivated"

    def __init__(self) -> None:
        super().__init__("The account is already deactivated.")


class CannotDeactivateSelf(Conflict):
    error_type = "cannot_deactivate_self"

    def __init__(self) -> None:
        super().__init__("Administrators cannot deactivate their own account.")


class InvalidCurrentPassword(BadRequest):
    error_type = "invalid_current_password"

    def __init__(self) -> None:
        super().__init__("The current password is incorrect.")


class PasswordReuse(BusinessRuleViolation):
    error_type = "password_reuse"

    def __init__(self) -> None:
        super().__init__("The new password must differ from the current password.")


# ---------------------------------------------------------------- KYC (CUS-BR-21…24)
class KycVerificationFailed(BusinessRuleViolation):
    error_type = "kyc_verification_failed"

    def __init__(self, errors: list[dict]) -> None:
        super().__init__("KYC verification failed. Check the highlighted fields.", errors=errors)


class KycAlreadyVerified(Conflict):
    error_type = "kyc_already_verified"

    def __init__(self) -> None:
        super().__init__("Your KYC is already verified.")


class KycIdentityInUse(Conflict):
    error_type = "kyc_identity_in_use"

    def __init__(self) -> None:
        super().__init__("This PAN or Aadhaar is already verified on another account.")


class KycAttemptsExceeded(TooManyRequests):
    error_type = "kyc_attempts_exceeded"

    def __init__(self) -> None:
        super().__init__("Too many failed KYC attempts. Try again 24 hours after your first failed attempt.")


class KycNameLocked(Conflict):
    error_type = "kyc_name_locked"

    def __init__(self) -> None:
        super().__init__("Your name is bound to your verified KYC and cannot be changed.")
