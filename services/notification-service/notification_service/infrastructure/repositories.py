"""SQLAlchemy repositories and unit of work."""

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from insurance_shared.uow import SqlUnitOfWorkBase
from notification_service.domain.entities import (
    Channel,
    ClaimReference,
    Delivery,
    DeliveryStatus,
    Notification,
    Recipient,
    ReferenceType,
)
from notification_service.infrastructure.orm import (
    ClaimRefRow,
    DeliveryRow,
    NotificationRow,
    ProcessedEventRow,
    RecipientRow,
)


def _to_entity(row: NotificationRow, deliveries: list[DeliveryRow]) -> Notification:
    return Notification(
        id=row.id,
        customer_id=row.customer_id,
        source_event_id=row.source_event_id,
        event_type=row.event_type,
        template=row.template,
        title=row.title,
        body=row.body,
        reference_type=ReferenceType(row.reference_type),
        reference_id=row.reference_id,
        in_app=row.in_app,
        event_occurred_at=row.event_occurred_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
        read_at=row.read_at,
        deliveries=[
            Delivery(Channel(d.channel), DeliveryStatus(d.status), d.provider, d.attempted_at, d.reason)
            for d in deliveries
        ],
    )


class SqlNotificationRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def _deliveries(self, notification_id: str) -> list[DeliveryRow]:
        return list(self._s.scalars(select(DeliveryRow).where(DeliveryRow.notification_id == notification_id)))

    def add(self, n: Notification) -> None:
        self._s.add(NotificationRow(
            id=n.id, customer_id=n.customer_id, source_event_id=n.source_event_id, event_type=n.event_type,
            template=n.template, title=n.title, body=n.body, reference_type=n.reference_type.value,
            reference_id=n.reference_id, in_app=n.in_app, read_at=n.read_at, event_occurred_at=n.event_occurred_at,
            created_at=n.created_at, updated_at=n.updated_at,
        ))  # fmt: skip
        for d in n.deliveries:
            self._s.add(DeliveryRow(
                id=str(uuid.uuid4()), notification_id=n.id, channel=d.channel.value, status=d.status.value,
                reason=d.reason, provider=d.provider, attempted_at=d.attempted_at, created_at=n.created_at,
                updated_at=n.created_at,
            ))  # fmt: skip

    def get(self, notification_id: str) -> Notification | None:
        row = self._s.get(NotificationRow, notification_id)
        return _to_entity(row, self._deliveries(row.id)) if row else None

    def save_read_state(self, n: Notification) -> None:
        row = self._s.get(NotificationRow, n.id)
        assert row is not None
        row.read_at = n.read_at
        row.updated_at = n.updated_at

    def list_inbox(
        self, customer_id: str, *, unread_only: bool, limit: int, offset: int
    ) -> tuple[list[Notification], int]:
        conditions = [NotificationRow.customer_id == customer_id, NotificationRow.in_app.is_(True)]
        if unread_only:
            conditions.append(NotificationRow.read_at.is_(None))
        total = self._s.scalar(select(func.count()).select_from(NotificationRow).where(*conditions)) or 0
        rows = self._s.scalars(
            select(NotificationRow)
            .where(*conditions)
            .order_by(NotificationRow.created_at.desc(), NotificationRow.event_occurred_at.desc(), NotificationRow.id)
            .limit(limit)
            .offset(offset)
        )
        return [_to_entity(r, []) for r in rows], total

    def unread_count(self, customer_id: str) -> int:
        query = (
            select(func.count())
            .select_from(NotificationRow)
            .where(
                NotificationRow.customer_id == customer_id,
                NotificationRow.in_app.is_(True),
                NotificationRow.read_at.is_(None),
            )
        )
        return self._s.scalar(query) or 0


class SqlRecipientRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, customer_id: str) -> Recipient | None:
        row = self._s.get(RecipientRow, customer_id)
        if row is None:
            return None
        return Recipient(row.id, row.created_at, row.updated_at, row.email, row.phone, row.active)

    def save(self, r: Recipient) -> None:
        row = self._s.get(RecipientRow, r.customer_id)
        if row is None:
            row = RecipientRow(id=r.customer_id, created_at=r.created_at)
            self._s.add(row)
        row.email, row.phone, row.active, row.updated_at = r.email, r.phone, r.active, r.updated_at
        self._s.flush()  # visible to get() in the same unit of work


class SqlClaimReferenceRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, claim_id: str) -> ClaimReference | None:
        row = self._s.get(ClaimRefRow, claim_id)
        return ClaimReference(row.id, row.customer_id, row.claim_number) if row else None

    def save(self, ref: ClaimReference, now: datetime) -> None:
        row = self._s.get(ClaimRefRow, ref.claim_id)
        if row is None:
            self._s.add(ClaimRefRow(
                id=ref.claim_id, customer_id=ref.customer_id, claim_number=ref.claim_number,
                created_at=now, updated_at=now,
            ))  # fmt: skip
            self._s.flush()
            return
        row.customer_id, row.claim_number, row.updated_at = ref.customer_id, ref.claim_number, now


class SqlProcessedEventRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def exists(self, event_id: str) -> bool:
        return self._s.get(ProcessedEventRow, event_id) is not None

    def add(self, event_id: str, event_type: str, at: datetime) -> None:
        self._s.add(ProcessedEventRow(event_id=event_id, event_type=event_type, processed_at=at))


class SqlUnitOfWork(SqlUnitOfWorkBase):
    """No outbox: notification-service publishes nothing (database-schema.md)."""

    def _bind(self, session: Session) -> None:
        self.notifications = SqlNotificationRepository(session)
        self.recipients = SqlRecipientRepository(session)
        self.claim_refs = SqlClaimReferenceRepository(session)
        self.processed_events = SqlProcessedEventRepository(session)
