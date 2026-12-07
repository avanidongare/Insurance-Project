"""Access audit (skill.md SEC-12): who read or changed which record, and which records were sent to an LLM.

Technical concern shared by every service (AR-05): each service maps :class:`AccessAuditMixin` onto its own
declarative ``Base`` (its own database, AR-01) and builds one :class:`AccessAuditor`. Rows hold ids only — never
request or response bodies, never personal data.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Index, Integer, String, func, select
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, sessionmaker

from insurance_shared.db import UTCDateTime

logger = logging.getLogger("insurance.audit")

ACTIONS = frozenset({"read", "create", "update", "delete", "ai_input"})
OUTCOMES = frozenset({"allowed", "denied", "error"})


def outcome_for(status_code: int) -> str:
    """SEC-12: 2xx/3xx allowed; 401/403/404/429 denied (authentication, authorisation, IDOR, rate limit, SEC-15);
    other errors error."""
    if status_code < 400:
        return "allowed"
    return "denied" if status_code in (401, 403, 404, 429) else "error"


class AccessAuditMixin:
    """Columns of ``access_audit_log`` (see any service's specs/database-schema.md)."""

    __tablename__ = "access_audit_log"

    @declared_attr.directive
    def __table_args__(cls) -> tuple:
        return (
            Index("ix_access_audit_actor", "actor_id", "occurred_at"),
            Index("ix_access_audit_resource", "resource_id", "occurred_at"),
        )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    method: Mapped[str | None] = mapped_column(String(8), nullable=True)
    route: Mapped[str | None] = mapped_column(String(200), nullable=True)
    resource_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(8), nullable=False)
    detail: Mapped[str | None] = mapped_column(String(200), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


@dataclass(frozen=True, slots=True)
class AccessEntry:
    id: str
    occurred_at: datetime
    actor_id: str | None
    actor_role: str | None
    action: str
    method: str | None
    route: str | None
    resource_type: str | None
    resource_id: str | None
    status_code: int | None
    outcome: str
    detail: str | None
    correlation_id: str | None


def _clip(value: Any, size: int) -> Any:
    return value[:size] if isinstance(value, str) else value


class AccessAuditor:
    """Writes and queries one service's ``access_audit_log``. A failed write is logged, never raised (SEC-12)."""

    def __init__(
        self,
        session_factory: sessionmaker,
        model: type,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sessions = session_factory
        self._model = model
        self._clock = clock

    def record(
        self,
        *,
        action: str,
        outcome: str,
        actor_id: str | None = None,
        actor_role: str | None = None,
        method: str | None = None,
        route: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        status_code: int | None = None,
        detail: str | None = None,
        correlation_id: str | None = None,
    ) -> None:
        try:
            row = self._model(
                id=str(uuid.uuid4()),
                occurred_at=self._clock(),
                actor_id=_clip(actor_id, 64),
                actor_role=_clip(actor_role, 16),
                action=action,
                method=_clip(method, 8),
                route=_clip(route, 200),
                resource_type=_clip(resource_type, 40),
                resource_id=_clip(resource_id, 64),
                status_code=status_code,
                outcome=outcome,
                detail=_clip(detail, 200),
                correlation_id=_clip(correlation_id, 64),
            )
            with self._sessions() as session:
                session.add(row)
                session.commit()
        except Exception:
            logger.exception("access audit write failed", extra={"audit_action": action, "route": route})

    def record_ai(
        self,
        *,
        agent: str,
        resource_type: str,
        resource_id: str | None,
        provider: str,
        model: str | None,
        sent: bool,
        reason: str | None = None,
        correlation_id: str | None = None,
    ) -> None:
        """SEC-12: a record's data was sent to an external LLM (``sent``), or the guardrail blocked it."""
        detail = f"{provider}/{model or '?'}" + ("" if sent else f" blocked:{reason or 'guardrail'}")
        self.record(
            action="ai_input",
            outcome="allowed" if sent else "denied",
            actor_id=f"ai:{agent}",
            actor_role="AI",
            resource_type=resource_type,
            resource_id=resource_id,
            detail=detail,
            correlation_id=correlation_id,
        )

    def query(
        self,
        *,
        actor_id: str | None = None,
        resource_id: str | None = None,
        action: str | None = None,
        since: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AccessEntry], int]:
        m = self._model
        conditions = []
        if actor_id:
            conditions.append(m.actor_id == actor_id)
        if resource_id:
            conditions.append(m.resource_id == resource_id)
        if action:
            conditions.append(m.action == action)
        if since:
            conditions.append(m.occurred_at >= since)
        with self._sessions() as session:
            total = session.scalar(select(func.count()).select_from(m).where(*conditions)) or 0
            rows = session.scalars(
                select(m).where(*conditions).order_by(m.occurred_at.desc(), m.id.desc()).limit(limit).offset(offset)
            ).all()
            items = [
                AccessEntry(
                    id=r.id,
                    occurred_at=r.occurred_at,
                    actor_id=r.actor_id,
                    actor_role=r.actor_role,
                    action=r.action,
                    method=r.method,
                    route=r.route,
                    resource_type=r.resource_type,
                    resource_id=r.resource_id,
                    status_code=r.status_code,
                    outcome=r.outcome,
                    detail=r.detail,
                    correlation_id=r.correlation_id,
                )
                for r in rows
            ]
        return items, int(total)
