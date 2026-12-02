"""Cross-service event flow (docs/event-flow.md Flow 1) using the in-memory bus.

Simulates notification-service consuming customer.* events with an idempotent consumer (AR-07).
"""

from insurance_shared.messaging import EventEnvelope, InMemoryEventBus


class IdempotentNotificationConsumer:
    """Reference consumer behaviour required of every service: dedupe on event_id."""

    def __init__(self) -> None:
        self.processed: set[str] = set()
        self.sent: list[tuple[str, str]] = []

    def handle(self, event: EventEnvelope) -> None:
        if event.event_id in self.processed:
            return
        self.processed.add(event.event_id)
        self.sent.append((event.event_type, event.data["customer_id"]))


def test_registration_event_reaches_consumer_once(customer_client) -> None:
    bus: InMemoryEventBus = customer_client.app.state.publisher
    consumer = IdempotentNotificationConsumer()
    bus.subscribe("customer.registered", consumer.handle)

    response = customer_client.post(
        "/api/v1/customers",
        json={
            "full_name": "Kiran Rao",
            "email": "kiran@example.com",
            "phone": "9000000001",
            "date_of_birth": "1985-01-01",
            "password": "Str0ngPassw0rd",
            "address": {"line1": "1 Park St", "city": "Kolkata", "state": "WB", "pincode": "700016"},
        },
        headers={"X-Correlation-ID": "flow-test-0001"},
    )
    assert response.status_code == 201
    event = bus.of_type("customer.registered")[0]
    assert event.correlation_id == "flow-test-0001"
    assert event.source == "customer-service"
    assert event.event_version == 1

    consumer.handle(event)  # redelivery (at-least-once) must be a no-op
    assert consumer.sent == [("customer.registered", response.json()["id"])]


def test_envelope_round_trips_through_json() -> None:
    event = EventEnvelope.create("claim.submitted", "claim-service", {"claim_id": "c1", "amount": "55000.00"})
    assert EventEnvelope.model_validate_json(event.model_dump_json()) == event
