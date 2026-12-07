"""Application-layer tests with in-memory fakes (test-scenario #9)."""

from datetime import UTC, datetime
from typing import Self

from insurance_shared.messaging import EventEnvelope
from policy_service.application.services import PolicyApplicationService

NOW = datetime(2026, 6, 15, 6, 0, tzinfo=UTC)


class _AlwaysVerified:
    def kyc_status(self, customer_id: str) -> str:
        return "VERIFIED"


class FakeCustomers:
    def __init__(self) -> None:
        self.deactivated: dict[str, datetime] = {}

    def is_deactivated(self, customer_id: str) -> bool:
        return customer_id in self.deactivated

    def mark_deactivated(self, customer_id: str, at: datetime) -> None:
        self.deactivated.setdefault(customer_id, at)


class FakeProcessed:
    def __init__(self) -> None:
        self.ids: set[str] = set()

    def exists(self, event_id: str) -> bool:
        return event_id in self.ids

    def add(self, event_id: str, event_type: str, at: datetime) -> None:
        self.ids.add(event_id)


class FakeUow:
    def __init__(self, customers: FakeCustomers, processed: FakeProcessed) -> None:
        self.customers, self.processed_events = customers, processed
        self.commits = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def commit(self) -> None:
        self.commits += 1


def test_customer_deactivated_idempotent() -> None:
    """POL-BR-08, POL-BR-19 / AC-POL-16: redelivery of the same event is a no-op."""
    customers, processed = FakeCustomers(), FakeProcessed()
    service = PolicyApplicationService(  # type: ignore[arg-type]
        lambda: FakeUow(customers, processed),  # type: ignore[arg-type,return-value]
        clock=lambda: NOW,
        kyc=_AlwaysVerified(),
    )
    event = EventEnvelope.create("customer.deactivated", "customer-service", {"customer_id": "c1"})

    assert service.handle_customer_deactivated(event) is True
    assert service.handle_customer_deactivated(event) is False
    assert customers.deactivated == {"c1": event.occurred_at}
    assert processed.ids == {event.event_id}
