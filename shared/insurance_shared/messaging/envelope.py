"""Event envelope v1 (docs/event-flow.md)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from insurance_shared.logging import correlation_id_var


class EventEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: str
    event_version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str
    correlation_id: str | None = None
    data: dict[str, Any]

    @classmethod
    def create(
        cls, event_type: str, source: str, data: dict[str, Any], *, occurred_at: datetime | None = None
    ) -> "EventEnvelope":
        return cls(
            event_type=event_type,
            source=source,
            data=data,
            correlation_id=correlation_id_var.get(),
            occurred_at=occurred_at or datetime.now(UTC),
        )
