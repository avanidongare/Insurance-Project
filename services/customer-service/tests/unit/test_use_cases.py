"""Application-layer tests with in-memory fakes (no DB, no HTTP) — test-scenarios #8, #9."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from datetime import UTC, date, datetime
from typing import Self

import pytest

from customer_service.application.dto import RegisterCustomerCommand, UpdateCustomerCommand
from customer_service.application.services import CustomerApplicationService
from customer_service.domain.entities import Account, AccountStatus, Address, CustomerProfile
from customer_service.domain.errors import (
    AccountDeactivated,
    CannotDeactivateSelf,
    CustomerNotFound,
    EmailAlreadyRegistered,
    InvalidCredentials,
    UnderageCustomer,
)
from customer_service.domain.kyc import KycRecord
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security import PasswordHasher, TokenService, TokenSettings
from insurance_shared.security.principal import Principal, Role

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
SECRET = "unit-test-secret-unit-test-secret-0123"


class FakeStore:
    def __init__(self) -> None:
        self.accounts: dict[str, Account] = {}
        self.profiles: dict[str, CustomerProfile] = {}
        self.outbox: list[EventEnvelope] = []
        self.kyc: dict[str, KycRecord] = {}


class FakeKyc:
    def __init__(self, store: FakeStore) -> None:
        self.s = store

    def get(self, customer_id: str) -> KycRecord | None:
        return self.s.kyc.get(customer_id)

    def save(self, record: KycRecord) -> None:
        self.s.kyc[record.customer_id] = record

    def verified_identity_exists(self, *, pan_digest: str, aadhaar_digest: str, exclude_customer_id: str) -> bool:
        return any(
            r.is_verified
            and r.customer_id != exclude_customer_id
            and (r.pan_digest == pan_digest or r.aadhaar_digest == aadhaar_digest)
            for r in self.s.kyc.values()
        )


class FakeAccounts:
    def __init__(self, store: FakeStore) -> None:
        self.s = store

    def get(self, account_id: str) -> Account | None:
        return self.s.accounts.get(account_id)

    def get_by_email(self, email: str) -> Account | None:
        return next((a for a in self.s.accounts.values() if a.email == email), None)

    def add(self, account: Account) -> None:
        self.s.accounts[account.id] = account

    save = add


class FakeCustomers:
    def __init__(self, store: FakeStore) -> None:
        self.s = store

    def get(self, customer_id: str) -> CustomerProfile | None:
        return self.s.profiles.get(customer_id)

    def add(self, profile: CustomerProfile) -> None:
        self.s.profiles[profile.id] = profile

    save = add

    def list(self, *, limit: int, offset: int, status: AccountStatus | None):  # type: ignore[no-untyped-def]
        rows = [(p, self.s.accounts[p.id]) for p in self.s.profiles.values()]
        rows = [r for r in rows if status is None or r[1].status is status]
        return rows[offset : offset + limit], len(rows)


class FakeUow:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.accounts = FakeAccounts(store)
        self.customers = FakeCustomers(store)
        self.kyc = FakeKyc(store)
        self._events: list[EventEnvelope] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self._events.clear()

    def add_event(self, event: EventEnvelope) -> None:
        self._events.append(event)

    def commit(self) -> None:
        self.store.outbox.extend(self._events)
        self._events.clear()


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def service(store: FakeStore) -> CustomerApplicationService:
    return CustomerApplicationService(
        uow_factory=lambda: FakeUow(store),
        hasher=PasswordHasher(1_000),
        tokens=TokenService(TokenSettings(SECRET, "iss", "aud")),
        clock=lambda: NOW,
    )


def _cmd(**overrides: object) -> RegisterCustomerCommand:
    values: dict = {
        "full_name": "Asha Verma",
        "email": " Asha@Example.com ",
        "phone": "+919876543210",
        "date_of_birth": date(1990, 1, 1),
        "password": "Str0ngPassw0rd",
        "address": Address(line1="1 A St", city="Pune", state="MH", pincode="411001"),
    }
    values.update(overrides)
    return RegisterCustomerCommand(**values)


def test_register_persists_hashed_password_and_outbox_event(service, store) -> None:
    """AC-CUS-01, CUS-BR-17, CUS-BR-19."""
    view = service.register_customer(_cmd())
    assert view.account.email == "asha@example.com"
    assert view.account.role is Role.CUSTOMER
    assert view.account.password_hash.startswith("pbkdf2_sha256$")
    assert [e.event_type for e in store.outbox] == ["customer.registered"]
    assert "password" not in store.outbox[0].data


def test_register_duplicate_email_conflict(service) -> None:
    """AC-CUS-02."""
    service.register_customer(_cmd())
    with pytest.raises(EmailAlreadyRegistered):
        service.register_customer(_cmd(email="ASHA@example.com"))


def test_register_underage(service) -> None:
    with pytest.raises(UnderageCustomer):
        service.register_customer(_cmd(date_of_birth=date(2008, 12, 2)))


def test_update_without_changes_emits_no_event(service, store) -> None:
    """AC-CUS-12, CUS-BR-16."""
    view = service.register_customer(_cmd())
    store.outbox.clear()
    principal = Principal(view.account.id, Role.CUSTOMER)
    service.update_own_profile(principal, UpdateCustomerCommand(full_name="Asha Verma"))
    assert store.outbox == []
    service.update_own_profile(principal, UpdateCustomerCommand(full_name="Asha V Verma"))
    assert store.outbox[0].data["changed_fields"] == ["full_name"]
    assert store.accounts[view.account.id].display_name == "Asha V Verma"


def test_authenticate_unknown_and_deactivated(service) -> None:
    view = service.register_customer(_cmd())
    with pytest.raises(InvalidCredentials):
        service.authenticate("nobody@example.com", "Str0ngPassw0rd")
    admin = Principal("admin-id", Role.ADMIN)
    service.deactivate_customer(admin, view.account.id)
    with pytest.raises(AccountDeactivated):
        service.authenticate("asha@example.com", "Str0ngPassw0rd")


def test_customer_cannot_read_other_customer(service) -> None:
    """CUS-BR-11."""
    a = service.register_customer(_cmd())
    b = service.register_customer(_cmd(email="b@example.com"))
    with pytest.raises(CustomerNotFound):
        service.get_customer(Principal(a.account.id, Role.CUSTOMER), b.account.id)
    assert service.get_customer(Principal("adj", Role.ADJUSTER), b.account.id).profile.id == b.account.id


def test_admin_cannot_deactivate_self(service) -> None:
    with pytest.raises(CannotDeactivateSelf):
        service.deactivate_customer(Principal("x", Role.ADMIN), "x")
