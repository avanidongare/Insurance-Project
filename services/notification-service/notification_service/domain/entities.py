"""Notification aggregate, deliveries and the local projections it relies on (NOT-BR-03..08, 12)."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Channel(StrEnum):
    EMAIL = "EMAIL"
    SMS = "SMS"
    IN_APP = "IN_APP"


class DeliveryStatus(StrEnum):
    SENT = "SENT"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


class ReferenceType(StrEnum):
    CUSTOMER = "CUSTOMER"
    POLICY = "POLICY"
    CLAIM = "CLAIM"


NO_CONTACT = "no_contact"
RECIPIENT_INACTIVE = "recipient_inactive"
SENDER_ERROR = "sender_error"


@dataclass(slots=True)
class Recipient:
    """Contact projection of a customer (NOT-BR-05). ``email``/``phone`` are PII and never logged."""

    customer_id: str
    created_at: datetime
    updated_at: datetime
    email: str | None = None
    phone: str | None = None
    active: bool = True

    def register(self, email: str, now: datetime) -> None:
        """Out-of-order tolerant: registration never re-activates a deactivated recipient."""
        self.email = email
        self.updated_at = now

    def deactivate(self, now: datetime) -> None:
        self.active = False
        self.updated_at = now


def skip_reason(channel: Channel, recipient: Recipient | None) -> str | None:
    """NOT-BR-06: why an external channel cannot be used, or None if it can."""
    if channel is Channel.IN_APP:
        return None
    contact = None
    if recipient is not None:
        contact = recipient.email if channel is Channel.EMAIL else recipient.phone
    if not contact:
        return NO_CONTACT
    if recipient is not None and not recipient.active:
        return RECIPIENT_INACTIVE
    return None


@dataclass(frozen=True, slots=True)
class ClaimReference:
    """claim_id -> owner projection (NOT-BR-10)."""

    claim_id: str
    customer_id: str
    claim_number: str


@dataclass(frozen=True, slots=True)
class Message:
    """Rendered template (NOT-BR-04)."""

    customer_id: str
    template: str
    title: str
    body: str
    channels: tuple[Channel, ...]
    reference_type: ReferenceType
    reference_id: str


@dataclass(frozen=True, slots=True)
class Delivery:
    channel: Channel
    status: DeliveryStatus
    provider: str
    attempted_at: datetime
    reason: str | None = None


@dataclass(slots=True)
class Notification:
    id: str
    customer_id: str
    source_event_id: str
    event_type: str
    template: str
    title: str
    body: str
    reference_type: ReferenceType
    reference_id: str
    in_app: bool
    event_occurred_at: datetime
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None = None
    deliveries: list[Delivery] = field(default_factory=list)

    @classmethod
    def from_message(
        cls,
        notification_id: str,
        message: Message,
        event_id: str,
        event_type: str,
        occurred_at: datetime,
        now: datetime,
    ) -> "Notification":
        return cls(
            id=notification_id,
            customer_id=message.customer_id,
            source_event_id=event_id,
            event_type=event_type,
            template=message.template,
            title=message.title,
            body=message.body,
            reference_type=message.reference_type,
            reference_id=message.reference_id,
            in_app=Channel.IN_APP in message.channels,
            event_occurred_at=occurred_at,
            created_at=now,
            updated_at=now,
        )

    @property
    def is_read(self) -> bool:
        return self.read_at is not None

    def record(self, delivery: Delivery) -> None:
        self.deliveries.append(delivery)

    def mark_read(self, now: datetime) -> bool:
        """NOT-BR-12: idempotent; returns False if it was already read."""
        if self.read_at is not None:
            return False
        self.read_at = now
        self.updated_at = now
        return True
