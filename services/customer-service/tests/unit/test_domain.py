"""Unit tests for domain rules and entities (test-scenarios #1-#5)."""

from datetime import UTC, date, datetime, timedelta

import pytest

from customer_service.domain.entities import Account, AccountStatus, Address, CustomerProfile
from customer_service.domain.errors import AccountAlreadyDeactivated, UnderageCustomer
from customer_service.domain.rules import (
    age_on,
    normalize_email,
    normalize_full_name,
    normalize_phone,
    validate_date_of_birth,
    validate_password_policy,
    validate_pincode,
)
from insurance_shared.errors import ValidationFailed
from insurance_shared.security.principal import Role

TODAY = date(2026, 12, 1)
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("dob", "outcome"),
    [
        (date(2008, 12, 1), "ok"),  # exactly 18 today (AC-CUS-03)
        (date(2008, 12, 2), UnderageCustomer),  # one day short
        (date(1905, 12, 2), "ok"),  # 120 years, 364 days
        (date(1905, 12, 1), ValidationFailed),  # 121st birthday today
        (date(2026, 12, 2), ValidationFailed),  # future
    ],
)
def test_age_rule_boundaries(dob: date, outcome: object) -> None:
    """CUS-BR-03 / BR-09."""
    if outcome == "ok":
        validate_date_of_birth(dob, TODAY)
    else:
        with pytest.raises(outcome):  # type: ignore[arg-type]
            validate_date_of_birth(dob, TODAY)


def test_age_on_handles_leap_day_birthdays() -> None:
    assert age_on(date(2008, 2, 29), date(2026, 2, 28)) == 17
    assert age_on(date(2008, 2, 29), date(2026, 3, 1)) == 18


@pytest.mark.parametrize(
    ("password", "valid"),
    [
        ("Str0ngPassw0rd", True),
        ("Abcdefghi1", True),  # exactly 10
        ("Abcdefgh1", False),  # 9 chars
        ("abcdefghij1", False),  # no upper
        ("ABCDEFGHIJ1", False),  # no lower
        ("Abcdefghijk", False),  # no digit
        ("A1" + "a" * 126, True),  # 128
        ("A1" + "a" * 127, False),  # 129
    ],
)
def test_password_policy(password: str, valid: bool) -> None:
    """CUS-BR-04 / AC-CUS-04."""
    if valid:
        assert validate_password_policy(password) == password
    else:
        with pytest.raises(ValidationFailed):
            validate_password_policy(password)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9876543210", "+919876543210"),
        ("+91 98765-43210", "+919876543210"),
        ("09876543210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("6000000000", "+916000000000"),
    ],
)
def test_phone_normalisation(raw: str, expected: str) -> None:
    """CUS-BR-05."""
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", ["5876543210", "98765", "+1 9876543210", "98765432101", "abcdefghij", ""])
def test_phone_rejects_invalid(raw: str) -> None:
    with pytest.raises(ValidationFailed):
        normalize_phone(raw)


def test_pincode_and_name() -> None:
    """CUS-BR-06, CUS-BR-07."""
    assert validate_pincode("411001") == "411001"
    for bad in ("011001", "41100", "4110011", "41100a"):
        with pytest.raises(ValidationFailed):
            validate_pincode(bad)
    assert normalize_full_name("  Asha   Verma ") == "Asha Verma"
    assert normalize_full_name("D'Souza-Rao Jr.") == "D'Souza-Rao Jr."
    for bad in ("A", "Asha1", "<script>", "x" * 101):
        with pytest.raises(ValidationFailed):
            normalize_full_name(bad)
    assert normalize_email("  Asha@Example.COM ") == "asha@example.com"


def _account() -> Account:
    return Account(id="a1", email="a@x.com", password_hash="h", role=Role.CUSTOMER, display_name="A")


def test_lockout_after_max_failures_and_expiry() -> None:
    """CUS-BR-08 / AC-CUS-08."""
    account = _account()
    for _ in range(4):
        account.register_failed_login(NOW, 5, timedelta(minutes=15))
    assert not account.is_locked(NOW)
    account.register_failed_login(NOW, 5, timedelta(minutes=15))
    assert account.is_locked(NOW)
    assert account.is_locked(NOW + timedelta(minutes=14, seconds=59))
    assert not account.is_locked(NOW + timedelta(minutes=15))


def test_lockout_counter_restarts_after_lock_expired() -> None:
    account = _account()
    for _ in range(5):
        account.register_failed_login(NOW, 5, timedelta(minutes=15))
    later = NOW + timedelta(minutes=16)
    account.register_failed_login(later, 5, timedelta(minutes=15))
    assert account.failed_login_attempts == 1
    assert not account.is_locked(later)


def test_lockout_success_resets_counter() -> None:
    account = _account()
    account.register_failed_login(NOW, 5, timedelta(minutes=15))
    account.register_successful_login(NOW)
    assert account.failed_login_attempts == 0
    assert account.last_login_at == NOW


def test_deactivate_twice_raises() -> None:
    """CUS-BR-13."""
    account = _account()
    account.deactivate(NOW)
    assert account.status is AccountStatus.DEACTIVATED
    with pytest.raises(AccountAlreadyDeactivated):
        account.deactivate(NOW)


def test_profile_apply_update_reports_only_changed_fields() -> None:
    """CUS-BR-16."""
    address = Address(line1="1 A St", city="Pune", state="MH", pincode="411001")
    profile = CustomerProfile(
        id="c1", full_name="A B", phone="+919876543210", date_of_birth=date(1990, 1, 1), address=address
    )
    assert profile.apply_update(NOW, full_name="A B", phone="+919876543210", address=address) == []
    assert profile.version == 1
    assert profile.apply_update(NOW, phone="+919999999999") == ["phone"]
    assert profile.version == 2
