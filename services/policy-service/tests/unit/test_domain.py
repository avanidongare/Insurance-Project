"""Unit tests for policy domain rules (test-scenarios #4-#8)."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from insurance_shared.errors import ValidationFailed
from policy_service.domain.entities import Policy, PolicyAction, PolicyStatus, Quote, Vehicle
from policy_service.domain.errors import (
    InvalidStateTransition,
    PolicyAlreadyCancelled,
    PolicyCancelledCannotRenew,
    QuoteAlreadyUsed,
    QuoteExpired,
    RenewalGracePeriodElapsed,
    RenewalWindowNotOpen,
)
from policy_service.domain.pricing import PolicyType, Premium, VehicleType
from policy_service.domain.rules import add_years, business_date, normalize_registration, term_end

NOW = datetime(2026, 6, 15, 6, 0, tzinfo=UTC)
PREMIUM = Premium(*(Decimal("1.00"),) * 5)
VEHICLE = Vehicle("MH12AB1234", VehicleType.PRIVATE_CAR, "Maruti", "Swift", 2023, 1197)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("MH12AB1234", "MH12AB1234"),
        ("mh 12 ab 1234", "MH12AB1234"),
        ("MH-12-AB-1234", "MH12AB1234"),
        ("DL3CAB1234", "DL3CAB1234"),
        ("KA011234", "KA011234"),
    ],
)
def test_registration_normalisation(raw: str, expected: str) -> None:
    """POL-BR-03."""
    assert normalize_registration(raw) == expected


@pytest.mark.parametrize("raw", ["", "12AB1234", "MH12ABCD1234", "MH12AB123", "MH12AB12345", "M@12AB1234"])
def test_registration_rejects(raw: str) -> None:
    with pytest.raises(ValidationFailed):
        normalize_registration(raw)


def test_term_end_dates() -> None:
    """POL-BR-06: one year less a day; 29 Feb handled."""
    assert term_end(date(2026, 6, 15)) == date(2027, 6, 14)
    assert term_end(date(2026, 1, 1)) == date(2026, 12, 31)
    assert add_years(date(2028, 2, 29), 1) == date(2029, 2, 28)
    assert term_end(date(2028, 2, 29)) == date(2029, 2, 27)


def test_business_date_is_ist() -> None:
    """20:00 UTC on 14 Jun is already 15 Jun in India."""
    assert business_date(datetime(2026, 6, 14, 18, 29, tzinfo=UTC)) == date(2026, 6, 14)
    assert business_date(datetime(2026, 6, 14, 18, 30, tzinfo=UTC)) == date(2026, 6, 15)


def _policy(status: PolicyStatus = PolicyStatus.ACTIVE, end: date = date(2027, 6, 14)) -> Policy:
    return Policy(
        id="p1",
        policy_number="POL-2026-ABCDEF12",
        customer_id="c1",
        quote_id="q1",
        policy_type=PolicyType.COMPREHENSIVE,
        vehicle=VEHICLE,
        idv=Decimal("500000.00"),
        sum_insured=Decimal("500000.00"),
        premium=PREMIUM,
        inception_date=end - timedelta(days=364),
        start_date=end - timedelta(days=364),
        end_date=end,
        status=status,
    )


def test_renewal_rules() -> None:
    """POL-BR-10..12 / AC-POL-12..14."""
    end = date(2027, 6, 14)
    active = _policy()
    with pytest.raises(RenewalWindowNotOpen):
        active.check_renewable(end - timedelta(days=31), 30, 90)
    assert active.check_renewable(end - timedelta(days=30), 30, 90) == end + timedelta(days=1)
    assert active.check_renewable(end, 30, 90) == end + timedelta(days=1)

    expired = _policy(PolicyStatus.EXPIRED)
    late = end + timedelta(days=90)
    assert expired.check_renewable(late, 30, 90) == late
    with pytest.raises(RenewalGracePeriodElapsed):
        expired.check_renewable(end + timedelta(days=91), 30, 90)

    cancelled = _policy(PolicyStatus.CANCELLED)
    for day in (end - timedelta(days=1), end, end + timedelta(days=10)):
        with pytest.raises(PolicyCancelledCannotRenew):  # BR-03, regardless of date
            cancelled.check_renewable(day, 30, 90)


def test_renew_moves_term_and_records_history() -> None:
    policy = _policy(PolicyStatus.EXPIRED)
    policy.renew(date(2027, 7, 1), PREMIUM, "c1", NOW)
    assert (policy.status, policy.start_date, policy.end_date, policy.term_number) == (
        PolicyStatus.ACTIVE,
        date(2027, 7, 1),
        date(2028, 6, 30),
        2,
    )
    assert policy.pending_history[-1].action is PolicyAction.RENEWED
    assert policy.pending_history[-1].from_status is PolicyStatus.EXPIRED


def test_expiry_and_cancel_rules() -> None:
    """POL-BR-09, POL-BR-14."""
    policy = _policy(end=date(2026, 6, 14))
    assert not policy.expire_if_due(date(2026, 6, 14), NOW)  # last day of cover is still ACTIVE
    assert policy.expire_if_due(date(2026, 6, 15), NOW)
    assert not policy.expire_if_due(date(2026, 6, 16), NOW)  # only once
    assert policy.status is PolicyStatus.EXPIRED
    with pytest.raises(InvalidStateTransition):
        policy.cancel("changed my mind", "c1", NOW)

    active = _policy()
    active.cancel("sold the car", "c1", NOW)
    assert active.status is PolicyStatus.CANCELLED and active.cancelled_at == NOW
    with pytest.raises(PolicyAlreadyCancelled):
        active.cancel("again please", "c1", NOW)


def test_quote_single_use_and_validity() -> None:
    """POL-BR-05."""
    quote = Quote(
        "q1",
        "c1",
        PolicyType.THIRD_PARTY,
        VEHICLE,
        None,
        Decimal("750000.00"),
        PREMIUM,
        valid_until=NOW + timedelta(days=7),
        created_at=NOW,
    )
    with pytest.raises(QuoteExpired):
        quote.consume(NOW + timedelta(days=7, seconds=1), "p1")
    quote.consume(NOW + timedelta(days=7), "p1")
    with pytest.raises(QuoteAlreadyUsed):
        quote.consume(NOW, "p2")
