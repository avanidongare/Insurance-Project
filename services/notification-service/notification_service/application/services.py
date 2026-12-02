"""Use cases for notification-service: event consumption (FR-NOT-01) and the customer inbox (FR-NOT-02)."""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from insurance_shared.errors import Forbidden
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role
from notification_service.application.ports import Clock, Sender, UnitOfWork
from notification_service.domain.entities import (
    SENDER_ERROR,
    Channel,
    ClaimReference,
    Delivery,
    DeliveryStatus,
    Message,
    Notification,
    Recipient,
    skip_reason,
)
from notification_service.domain.errors import ClaimReferenceNotFound, NotificationNotFound
from notification_service.domain.templates import TEMPLATES, render

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class InboxPage:
    items: list[Notification]
    total: int
    limit: int
    offset: int
    unread_count: int


class NotificationApplicationService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        senders: dict[Channel, Sender],
        clock: Clock,
        id_factory: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._uow_factory = uow_factory
        self._senders = senders
        self._clock = clock
        self._new_id = id_factory

    @property
    def consumed_event_types(self) -> list[str]:
        """NOT-BR-01."""
        return sorted(TEMPLATES)

    # ------------------------------------------------------------------ consumed events
    def handle_event(self, event: EventEnvelope) -> bool:
        """Idempotent dispatch (NOT-BR-02, AR-07). False for duplicates / unrelated types; raises to retry."""
        if event.event_type not in TEMPLATES:
            return False
        now = self._clock()
        with self._uow_factory() as uow:
            if uow.processed_events.exists(event.event_id):
                logger.info("duplicate event ignored", extra={"event_id": event.event_id})
                return False
            self._apply(event, now, uow)
            uow.processed_events.add(event.event_id, event.event_type, now)
            uow.commit()
        return True

    def _apply(self, event: EventEnvelope, now: datetime, uow: UnitOfWork) -> None:
        data = dict(event.data)
        if event.event_type == "customer.registered":
            self._upsert_recipient(uow, data, now, email=str(data.get("email") or "") or None)
        elif event.event_type in ("claim.submitted", "claim.status_changed"):
            self._save_claim_ref(uow, data, now)
        elif event.event_type == "fraud.review_completed":
            ref = uow.claim_refs.get(str(data.get("claim_id")))
            if ref is None:
                raise ClaimReferenceNotFound(str(data.get("claim_id")))  # NOT-BR-10: retry, then DLQ
            data |= {"customer_id": ref.customer_id, "claim_number": ref.claim_number}

        message = render(event.event_type, data)
        if message is None:
            logger.info("event does not notify the customer", extra={"event_type": event.event_type})
        else:
            self._notify(uow, message, event, now)

        if event.event_type == "customer.deactivated":  # NOT-BR-07: after the deactivation notice
            self._upsert_recipient(uow, data, now, deactivate=True)

    def _notify(self, uow: UnitOfWork, message: Message, event: EventEnvelope, now: datetime) -> None:
        notification = Notification.from_message(
            self._new_id(), message, event.event_id, event.event_type, event.occurred_at, now
        )
        recipient = uow.recipients.get(message.customer_id)
        for channel in message.channels:
            notification.record(self._deliver(channel, recipient, notification, now))
        uow.notifications.add(notification)
        logger.info(
            "notification created",
            extra={
                "event": "notification.created",
                "notification_id": notification.id,
                "customer_id": notification.customer_id,
                "event_type": event.event_type,
                "template": notification.template,
                # "channel=status" strings: a dict keyed "EMAIL" would be masked by the PII redactor.
                "deliveries": [f"{d.channel.value}={d.status.value}" for d in notification.deliveries],
            },
        )

    def _deliver(
        self, channel: Channel, recipient: Recipient | None, notification: Notification, now: datetime
    ) -> Delivery:
        """NOT-BR-06, NOT-BR-08."""
        if channel is Channel.IN_APP:
            return Delivery(channel, DeliveryStatus.SENT, "inbox", now)
        reason = skip_reason(channel, recipient)
        sender = self._senders.get(channel)
        if reason is not None or sender is None or recipient is None:
            return Delivery(channel, DeliveryStatus.SKIPPED, "none", now, reason or "no_sender")
        try:
            sender.send(recipient, notification)
        except Exception as exc:  # noqa: BLE001 - NOT-BR-08: a channel failure never loses the notification
            logger.warning(
                "notification delivery failed",
                extra={"notification_id": notification.id, "channel": channel.value, "error": type(exc).__name__},
            )
            return Delivery(channel, DeliveryStatus.FAILED, sender.provider, now, SENDER_ERROR)
        return Delivery(channel, DeliveryStatus.SENT, sender.provider, now)

    @staticmethod
    def _upsert_recipient(
        uow: UnitOfWork, data: dict, now: datetime, *, email: str | None = None, deactivate: bool = False
    ) -> None:
        """NOT-BR-05 (out-of-order tolerant)."""
        customer_id = str(data["customer_id"])
        recipient = uow.recipients.get(customer_id) or Recipient(customer_id, now, now)
        if email:
            recipient.register(email, now)
        if deactivate:
            recipient.deactivate(now)
        uow.recipients.save(recipient)

    @staticmethod
    def _save_claim_ref(uow: UnitOfWork, data: dict, now: datetime) -> None:
        """NOT-BR-10."""
        if data.get("claim_id") and data.get("customer_id") and data.get("claim_number"):
            ref = ClaimReference(str(data["claim_id"]), str(data["customer_id"]), str(data["claim_number"]))
            uow.claim_refs.save(ref, now)

    # ------------------------------------------------------------------ inbox API
    def list_inbox(self, principal: Principal, *, unread_only: bool, limit: int, offset: int) -> InboxPage:
        """FR-NOT-02, NOT-BR-11."""
        self._require_customer(principal)
        with self._uow_factory() as uow:
            items, total = uow.notifications.list_inbox(
                principal.subject, unread_only=unread_only, limit=limit, offset=offset
            )
            unread = uow.notifications.unread_count(principal.subject)
        return InboxPage(items, total, limit, offset, unread)

    def mark_read(self, principal: Principal, notification_id: str) -> Notification:
        """NOT-BR-11, NOT-BR-12."""
        self._require_customer(principal)
        now = self._clock()
        with self._uow_factory() as uow:
            notification = uow.notifications.get(notification_id)
            if notification is None or not notification.in_app or notification.customer_id != principal.subject:
                raise NotificationNotFound()  # IDOR -> 404 (SEC-04)
            if notification.mark_read(now):
                uow.notifications.save_read_state(notification)
                uow.commit()
                logger.info("notification read", extra={"notification_id": notification.id})
        return notification

    @staticmethod
    def _require_customer(principal: Principal) -> None:
        """NOT-BR-11 (also enforced at the API boundary)."""
        if principal.role is not Role.CUSTOMER:
            raise Forbidden("Only customers have a notification inbox.")
