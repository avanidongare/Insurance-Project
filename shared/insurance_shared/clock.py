"""Time helpers shared by services. Business dates are evaluated in India Standard Time."""

from datetime import UTC, date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # India has no DST; avoids a tzdata dependency


def utcnow() -> datetime:
    return datetime.now(UTC)


def business_date(now: datetime) -> date:
    """'Today' for business rules, evaluated in IST."""
    if now.tzinfo is None:
        raise ValueError("aware datetime required")
    return now.astimezone(IST).date()
