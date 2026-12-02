"""Transactional outbox relay (ADR-002, NFR-06)."""

import logging
import threading
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.messaging.publisher import EventPublisher

logger = logging.getLogger("insurance.outbox")


class OutboxRelay:
    """Publishes unpublished outbox rows in creation order. Stops at the first failure to keep ordering."""

    def __init__(
        self, session_factory: sessionmaker, outbox_model: type, publisher: EventPublisher, batch_size: int = 100
    ) -> None:
        self._session_factory = session_factory
        self._model = outbox_model
        self._publisher = publisher
        self._batch_size = batch_size
        self._lock = threading.Lock()

    def flush(self) -> int:
        """Return the number of events published. Never raises: failures are retried on the next flush."""
        published = 0
        with self._lock, self._session_factory() as session:
            model = self._model
            rows = session.scalars(
                select(model)
                .where(model.published_at.is_(None))
                .order_by(model.created_at, model.id)
                .limit(self._batch_size)
            ).all()
            for row in rows:
                try:
                    self._publisher.publish(EventEnvelope.model_validate_json(row.payload))
                except Exception:
                    row.attempts += 1
                    logger.warning(
                        "outbox publish failed; will retry",
                        extra={"event_id": row.id, "event_type": row.event_type, "attempts": row.attempts},
                        exc_info=True,
                    )
                    break
                row.published_at = datetime.now(UTC)
                published += 1
            session.commit()
        if published:
            logger.info("outbox events published", extra={"count": published})
        return published
