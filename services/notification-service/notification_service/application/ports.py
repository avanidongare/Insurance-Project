"""Ports implemented by the infrastructure layer."""

from collections.abc import Callable
from datetime import datetime
from typing import Protocol, Self

from notification_service.domain.entities import ClaimReference, Notification, Recipient

Clock = Callable[[], datetime]


class Sender(Protocol):
    """External channel adapter (email / SMS) named by ``provider``; raises on failure (NOT-BR-08)."""

    provider: str

    def send(self, recipient: Recipient, notification: Notification) -> None: ...


class NotificationRepository(Protocol):
    def add(self, notification: Notification) -> None: ...

    def get(self, notification_id: str) -> Notification | None: ...

    def save_read_state(self, notification: Notification) -> None: ...

    def list_inbox(
        self, customer_id: str, *, unread_only: bool, limit: int, offset: int
    ) -> tuple[list[Notification], int]: ...

    def unread_count(self, customer_id: str) -> int: ...


class RecipientRepository(Protocol):
    def get(self, customer_id: str) -> Recipient | None: ...

    def save(self, recipient: Recipient) -> None: ...


class ClaimReferenceRepository(Protocol):
    def get(self, claim_id: str) -> ClaimReference | None: ...

    def save(self, reference: ClaimReference, now: datetime) -> None: ...


class ProcessedEventRepository(Protocol):
    def exists(self, event_id: str) -> bool: ...

    def add(self, event_id: str, event_type: str, at: datetime) -> None: ...


class UnitOfWork(Protocol):
    notifications: NotificationRepository
    recipients: RecipientRepository
    claim_refs: ClaimReferenceRepository
    processed_events: ProcessedEventRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def commit(self) -> None: ...
