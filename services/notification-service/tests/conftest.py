"""Fixtures for notification-service tests: temp DB, recording senders, frozen clock, event feeder, JWTs."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from insurance_shared.messaging import EventEnvelope
from insurance_shared.security import Role, TokenService, TokenSettings
from notification_service.config import NotificationSettings
from notification_service.domain.entities import Channel, Notification, Recipient
from notification_service.main import create_app

CUSTOMER_ID = "cust-1"
EMAIL = "meera@example.com"


class FrozenClock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def tick(self, seconds: int = 1) -> None:
        self.now += timedelta(seconds=seconds)


class RecordingSender:
    provider = "log"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = False

    def send(self, recipient: Recipient, notification: Notification) -> None:
        if self.fail:
            raise ConnectionError(f"SMTP refused {recipient.email}")
        self.sent.append((recipient.customer_id, notification.template))


EVENT_DATA: dict[str, dict] = {
    "customer.registered": {"customer_id": CUSTOMER_ID, "full_name": "Meera Iyer", "email": EMAIL},
    "customer.updated": {"customer_id": CUSTOMER_ID, "changed_fields": ["full_name", "phone"]},
    "customer.deactivated": {"customer_id": CUSTOMER_ID},
    "policy.purchased": {
        "policy_id": "pol-1", "customer_id": CUSTOMER_ID, "policy_number": "POL-2026-00000001",
        "start_date": "2026-09-01", "end_date": "2027-08-31", "sum_insured": "500000.00",
    },
    "policy.renewed": {
        "policy_id": "pol-1", "customer_id": CUSTOMER_ID, "policy_number": "POL-2026-00000001",
        "new_start_date": "2027-09-01", "new_end_date": "2028-08-31", "term_number": 2,
    },
    "policy.cancelled": {
        "policy_id": "pol-1", "customer_id": CUSTOMER_ID, "policy_number": "POL-2026-00000001",
        "reason": "Vehicle sold",
    },
    "policy.expired": {
        "policy_id": "pol-1", "customer_id": CUSTOMER_ID, "policy_number": "POL-2026-00000001",
        "end_date": "2027-08-31",
    },
    "claim.submitted": {
        "claim_id": "clm-1", "claim_number": "CLM-2026-0000AB12", "customer_id": CUSTOMER_ID, "policy_id": "pol-1",
        "amount": "18000.00", "description": "Bumper damaged while parking.",
    },
    "claim.status_changed": {
        "claim_id": "clm-1", "claim_number": "CLM-2026-0000AB12", "customer_id": CUSTOMER_ID,
        "from_status": "IN_REVIEW", "to_status": "APPROVED", "reason": "Documents verified", "actor_id": "adj-1",
    },
    "fraud.review_completed": {
        "claim_id": "clm-1", "outcome": "CLEARED", "reviewer_id": "adj-1", "assessment_version": 1,
    },
}  # fmt: skip


def event(event_type: str, **overrides: object) -> EventEnvelope:
    return EventEnvelope.create(event_type, "test", EVENT_DATA[event_type] | overrides)


@pytest.fixture
def render_data() -> dict[str, dict]:
    """Event data as the service passes it to render() (fraud event enriched from the claim reference)."""
    fraud = EVENT_DATA["fraud.review_completed"] | {"customer_id": CUSTOMER_ID, "claim_number": "CLM-2026-0000AB12"}
    return EVENT_DATA | {"fraud.review_completed": fraud}


@pytest.fixture
def make_event() -> Callable[..., EventEnvelope]:
    return event


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 12, 2, 6, 0, tzinfo=UTC))


@pytest.fixture
def email_sender() -> RecordingSender:
    return RecordingSender()


@pytest.fixture
def settings(tmp_path: Path) -> NotificationSettings:
    return NotificationSettings(
        env="test", database_url=f"sqlite:///{(tmp_path / 'notification.db').as_posix()}", log_level="INFO"
    )


@pytest.fixture
def client(settings: NotificationSettings, clock: FrozenClock, email_sender: RecordingSender) -> Iterator[TestClient]:
    app = create_app(settings, clock=clock, senders={Channel.EMAIL: email_sender, Channel.SMS: RecordingSender()})
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def deliver(client: TestClient, clock: FrozenClock) -> Callable[..., bool]:
    """Deliver an event (built from EVENT_DATA + overrides, or a ready envelope); advances the clock 1 s."""

    def _deliver(event_or_type: EventEnvelope | str, **overrides: object) -> bool:
        envelope = event_or_type if isinstance(event_or_type, EventEnvelope) else event(event_or_type, **overrides)
        handled = client.app.state.notification_service.handle_event(envelope)
        clock.tick()
        return handled

    return _deliver


@pytest.fixture
def db(client: TestClient) -> Callable[..., list[tuple]]:
    from sqlalchemy import text

    def _query(sql: str, **params: object) -> list[tuple]:
        with client.app.state.engine.connect() as conn:
            return [tuple(row) for row in conn.execute(text(sql), params)]

    return _query


@pytest.fixture
def token(settings: NotificationSettings) -> Callable[..., dict[str, str]]:
    service = TokenService(TokenSettings(settings.jwt_secret, settings.jwt_issuer, settings.jwt_audience))

    def _token(role: Role = Role.CUSTOMER, subject: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {service.issue(subject or str(uuid.uuid4()), role).access_token}"}

    return _token


@pytest.fixture
def customer(token) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return token(Role.CUSTOMER, CUSTOMER_ID)
