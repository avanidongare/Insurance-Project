"""Framework-free domain error hierarchy. Mapped to RFC 7807 by ``fastapi_errors`` (AR-10)."""


class DomainError(Exception):
    status_code: int = 400
    error_type: str = "bad_request"
    title: str = "Bad Request"

    def __init__(self, detail: str, *, error_type: str | None = None, errors: list[dict] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.errors = errors  # optional field-level errors, e.g. [{"loc": ["body", "claim_amount"], ...}]
        if error_type is not None:
            self.error_type = error_type


class BadRequest(DomainError):
    pass


class ValidationFailed(DomainError, ValueError):
    """Also a ValueError so Pydantic validators can raise it directly."""

    status_code = 422
    error_type = "validation_error"
    title = "Unprocessable Entity"


class BusinessRuleViolation(DomainError):
    status_code = 422
    error_type = "business_rule_violation"
    title = "Unprocessable Entity"


class Unauthorized(DomainError):
    status_code = 401
    error_type = "not_authenticated"
    title = "Unauthorized"


class Forbidden(DomainError):
    status_code = 403
    error_type = "forbidden"
    title = "Forbidden"


class NotFound(DomainError):
    status_code = 404
    error_type = "not_found"
    title = "Not Found"


class Conflict(DomainError):
    status_code = 409
    error_type = "conflict"
    title = "Conflict"


class TooManyRequests(DomainError):
    status_code = 429
    error_type = "too_many_requests"
    title = "Too Many Requests"


class ServiceUnavailable(DomainError):
    """A required downstream dependency is unavailable (fail closed, never guess)."""

    status_code = 503
    error_type = "service_unavailable"
    title = "Service Unavailable"
