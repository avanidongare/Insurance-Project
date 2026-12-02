"""SQLAlchemy unit of work with transactional outbox (ADR-002, AR-06). Services subclass it."""

import logging
from collections.abc import Callable
from typing import ClassVar, Self

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from insurance_shared.errors import Conflict
from insurance_shared.messaging.envelope import EventEnvelope

logger = logging.getLogger("insurance.uow")


class SqlUnitOfWorkBase:
    """One business transaction. Subclasses set ``outbox_model`` and build repositories in ``_bind``."""

    outbox_model: ClassVar[type]

    def __init__(self, session_factory: sessionmaker, after_commit: Callable[[], object] | None = None) -> None:
        self._session_factory = session_factory
        self._after_commit = after_commit
        self._pending_events = False

    def __enter__(self) -> Self:
        self.session: Session = self._session_factory()
        self._pending_events = False
        self._bind(self.session)
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.session.rollback()
        self.session.close()

    def _bind(self, session: Session) -> None:
        """Create repositories for this transaction."""

    def _translate_integrity_error(self, exc: IntegrityError) -> Exception | None:
        """Map a constraint violation to a domain error; None re-raises the original."""
        return None

    def add_event(self, event: EventEnvelope) -> None:
        self.session.add(
            self.outbox_model(
                id=event.event_id,
                event_type=event.event_type,
                payload=event.model_dump_json(),
                created_at=event.occurred_at,
                attempts=0,
            )
        )
        self._pending_events = True

    def commit(self) -> None:
        try:
            self.session.commit()
        except StaleDataError as exc:
            self.session.rollback()
            raise Conflict(
                "The resource was modified concurrently; retry.", error_type="concurrent_modification"
            ) from exc
        except IntegrityError as exc:
            self.session.rollback()
            translated = self._translate_integrity_error(exc)
            if translated is not None:
                raise translated from exc
            raise
        if self._pending_events and self._after_commit is not None:
            self._pending_events = False
            try:
                self._after_commit()
            except Exception:  # relay failures must never fail the business transaction
                logger.warning("post-commit outbox flush failed", exc_info=True)
