"""Pure validation rules. Each function raises ``ValidationFailed`` (also a ValueError) or a domain error."""

import re
from datetime import date

from customer_service.domain.errors import UnderageCustomer
from insurance_shared.errors import ValidationFailed

MINIMUM_AGE = 18
MAXIMUM_AGE = 120
PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128

_PHONE_RE = re.compile(r"^(?:\+?91|0)?([6-9]\d{9})$")
_PINCODE_RE = re.compile(r"^[1-9]\d{5}$")
_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z .'\-]*$")


def age_on(date_of_birth: date, today: date) -> int:
    years = today.year - date_of_birth.year
    if (today.month, today.day) < (date_of_birth.month, date_of_birth.day):
        years -= 1
    return years


def validate_date_of_birth(date_of_birth: date, today: date) -> None:
    """CUS-BR-03 (BR-09): >= 18 on ``today``; not in the future; <= 120 years."""
    if date_of_birth > today:
        raise ValidationFailed("date_of_birth cannot be in the future.")
    age = age_on(date_of_birth, today)
    if age > MAXIMUM_AGE:
        raise ValidationFailed(f"date_of_birth implies an age above {MAXIMUM_AGE}.")
    if age < MINIMUM_AGE:
        raise UnderageCustomer(MINIMUM_AGE)


def validate_password_policy(password: str) -> str:
    """CUS-BR-04 (SEC-03)."""
    problems = []
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        problems.append(f"be {PASSWORD_MIN_LENGTH}-{PASSWORD_MAX_LENGTH} characters long")
    if not any(c.isupper() for c in password):
        problems.append("contain an uppercase letter")
    if not any(c.islower() for c in password):
        problems.append("contain a lowercase letter")
    if not any(c.isdigit() for c in password):
        problems.append("contain a digit")
    if problems:
        raise ValidationFailed("Password must " + ", ".join(problems) + ".")
    return password


def normalize_phone(raw: str) -> str:
    """CUS-BR-05: returns ``+91XXXXXXXXXX``."""
    compact = re.sub(r"[\s\-()]", "", raw or "")
    match = _PHONE_RE.fullmatch(compact)
    if not match:
        raise ValidationFailed("phone must be a valid Indian mobile number (10 digits starting 6-9).")
    return f"+91{match.group(1)}"


def validate_pincode(raw: str) -> str:
    """CUS-BR-06."""
    value = (raw or "").strip()
    if not _PINCODE_RE.fullmatch(value):
        raise ValidationFailed("pincode must be 6 digits and not start with 0.")
    return value


def normalize_full_name(raw: str) -> str:
    """CUS-BR-07."""
    value = " ".join((raw or "").split())
    if not 2 <= len(value) <= 100 or not _NAME_RE.fullmatch(value):
        raise ValidationFailed("full_name must be 2-100 letters, spaces, '.', \"'\" or '-'.")
    return value


def normalize_email(raw: str) -> str:
    """CUS-BR-01: trimmed and lower-cased."""
    return (raw or "").strip().lower()
