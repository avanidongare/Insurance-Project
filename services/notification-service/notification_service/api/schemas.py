"""Response models — specs/api-spec.md."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from notification_service.application.services import InboxPage
from notification_service.domain.entities import Notification


class NotificationResponse(BaseModel):
    id: str
    event_type: str
    template: str
    title: str
    body: str
    reference_type: Literal["CUSTOMER", "POLICY", "CLAIM"]
    reference_id: str
    read: bool
    read_at: datetime | None
    created_at: datetime

    @classmethod
    def of(cls, n: Notification) -> "NotificationResponse":
        return cls(
            id=n.id,
            event_type=n.event_type,
            template=n.template,
            title=n.title,
            body=n.body,
            reference_type=n.reference_type.value,  # type: ignore[arg-type]
            reference_id=n.reference_id,
            read=n.is_read,
            read_at=n.read_at,
            created_at=n.created_at,
        )


class NotificationPage(BaseModel):
    items: list[NotificationResponse]
    total: int
    limit: int
    offset: int
    unread_count: int

    @classmethod
    def of(cls, page: InboxPage) -> "NotificationPage":
        return cls(
            items=[NotificationResponse.of(n) for n in page.items],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
            unread_count=page.unread_count,
        )


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


class HealthResponse(BaseModel):
    status: str
    service: str | None = None
