"""Pure date and identifier rules."""

import re
from datetime import date, timedelta

from insurance_shared.clock import IST, business_date, utcnow
from insurance_shared.errors import ValidationFailed

__all__ = ["IST", "add_years", "business_date", "normalize_registration", "term_end", "utcnow"]
_REGISTRATION_RE = re.compile(r"^[A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}$")
MIN_MANUFACTURE_YEAR = 1980


def normalize_registration(raw: str) -> str:
    """POL-BR-03: strip spaces/hyphens, upper-case, validate."""
    value = re.sub(r"[\s\-]", "", raw or "").upper()
    if not _REGISTRATION_RE.fullmatch(value):
        raise ValidationFailed("registration_number must look like MH12AB1234.")
    return value


def add_years(day: date, years: int) -> date:
    """Same calendar day ``years`` later; 29 Feb maps to 28 Feb in non-leap years."""
    try:
        return day.replace(year=day.year + years)
    except ValueError:
        return day.replace(year=day.year + years, day=28)


def term_end(start: date) -> date:
    """POL-BR-06: one year less one day."""
    return add_years(start, 1) - timedelta(days=1)
