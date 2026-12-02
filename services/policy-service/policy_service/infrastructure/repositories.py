"""SQLAlchemy repositories and unit of work (maps rows <-> domain entities)."""

from __future__ import annotations  # a method named `list` shadows the builtin in class-level annotations

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from insurance_shared.errors import Conflict
from insurance_shared.uow import SqlUnitOfWorkBase
from policy_service.domain.entities import HistoryEntry, Policy, PolicyAction, PolicyStatus, Quote, Vehicle
from policy_service.domain.errors import QuoteAlreadyUsed
from policy_service.domain.pricing import PolicyType, Premium, VehicleType
from policy_service.infrastructure.orm import (
    DeactivatedCustomerRow,
    OutboxEventRow,
    PolicyHistoryRow,
    PolicyRow,
    ProcessedEventRow,
    QuoteRow,
)


def _vehicle(row: QuoteRow | PolicyRow) -> Vehicle:
    return Vehicle(
        registration_number=row.registration_number,
        vehicle_type=VehicleType(row.vehicle_type),
        make=row.make,
        model=row.model,
        manufacture_year=row.manufacture_year,
        engine_cc=row.engine_cc,
    )


def _premium(row: QuoteRow | PolicyRow) -> Premium:
    return Premium(row.tp_premium, row.od_premium, row.net_premium, row.gst, row.total_premium)


def _vehicle_premium_values(vehicle: Vehicle, premium: Premium, idv, sum_insured) -> dict:  # type: ignore[no-untyped-def]
    return {
        "registration_number": vehicle.registration_number,
        "vehicle_type": vehicle.vehicle_type.value,
        "make": vehicle.make,
        "model": vehicle.model,
        "manufacture_year": vehicle.manufacture_year,
        "engine_cc": vehicle.engine_cc,
        "idv": idv,
        "sum_insured": sum_insured,
        "tp_premium": premium.tp_premium,
        "od_premium": premium.od_premium,
        "net_premium": premium.net_premium,
        "gst": premium.gst,
        "total_premium": premium.total_premium,
    }


class SqlQuoteRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, quote_id: str) -> Quote | None:
        row = self._s.get(QuoteRow, quote_id)
        if row is None:
            return None
        return Quote(
            id=row.id,
            customer_id=row.customer_id,
            policy_type=PolicyType(row.policy_type),
            vehicle=_vehicle(row),
            idv=row.idv,
            sum_insured=row.sum_insured,
            premium=_premium(row),
            valid_until=row.valid_until,
            created_at=row.created_at,
            used_at=row.used_at,
            policy_id=row.policy_id,
        )

    def add(self, quote: Quote) -> None:
        self._s.add(
            QuoteRow(
                id=quote.id,
                customer_id=quote.customer_id,
                policy_type=quote.policy_type.value,
                valid_until=quote.valid_until,
                used_at=quote.used_at,
                policy_id=quote.policy_id,
                created_at=quote.created_at,
                **_vehicle_premium_values(quote.vehicle, quote.premium, quote.idv, quote.sum_insured),
            )
        )

    def save(self, quote: Quote) -> None:
        row = self._s.get(QuoteRow, quote.id)
        assert row is not None
        if row.used_at is not None and row.policy_id != quote.policy_id:
            raise QuoteAlreadyUsed()
        row.used_at = quote.used_at
        row.policy_id = quote.policy_id


class SqlPolicyRepository:
    def __init__(self, session: Session) -> None:
        self._s = session
        self._loaded_versions: dict[str, int] = {}

    def _to_entity(self, row: PolicyRow) -> Policy:
        self._loaded_versions[row.id] = row.version
        return Policy(
            id=row.id,
            policy_number=row.policy_number,
            customer_id=row.customer_id,
            quote_id=row.quote_id,
            policy_type=PolicyType(row.policy_type),
            vehicle=_vehicle(row),
            idv=row.idv,
            sum_insured=row.sum_insured,
            premium=_premium(row),
            inception_date=row.inception_date,
            start_date=row.start_date,
            end_date=row.end_date,
            status=PolicyStatus(row.status),
            term_number=row.term_number,
            cancelled_at=row.cancelled_at,
            cancellation_reason=row.cancellation_reason,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _values(p: Policy) -> dict:
        return {
            "policy_number": p.policy_number,
            "customer_id": p.customer_id,
            "quote_id": p.quote_id,
            "policy_type": p.policy_type.value,
            "status": p.status.value,
            "inception_date": p.inception_date,
            "start_date": p.start_date,
            "end_date": p.end_date,
            "term_number": p.term_number,
            "cancelled_at": p.cancelled_at,
            "cancellation_reason": p.cancellation_reason,
            "version": p.version,
            "created_at": p.created_at,
            "updated_at": p.updated_at,
            **_vehicle_premium_values(p.vehicle, p.premium, p.idv, p.sum_insured),
        }

    def _flush_history(self, policy: Policy) -> None:
        for entry in policy.pending_history:
            self._s.add(
                PolicyHistoryRow(
                    policy_id=entry.policy_id,
                    action=entry.action.value,
                    from_status=entry.from_status.value if entry.from_status else None,
                    to_status=entry.to_status.value,
                    actor_id=entry.actor_id,
                    reason=entry.reason,
                    occurred_at=entry.occurred_at,
                )
            )
        policy.pending_history.clear()

    def get(self, policy_id: str) -> Policy | None:
        row = self._s.get(PolicyRow, policy_id)
        return self._to_entity(row) if row else None

    def add(self, policy: Policy) -> None:
        self._s.add(PolicyRow(id=policy.id, **self._values(policy)))
        self._s.flush()  # history rows reference the policy
        self._loaded_versions[policy.id] = policy.version
        self._flush_history(policy)

    def save(self, policy: Policy) -> None:
        """POL-BR-20 optimistic locking: the row must still have the version we loaded."""
        row = self._s.get(PolicyRow, policy.id)
        assert row is not None
        if row.version != self._loaded_versions.get(policy.id):
            raise Conflict("The policy was modified concurrently; retry.", error_type="concurrent_modification")
        for key, value in self._values(policy).items():
            setattr(row, key, value)
        self._loaded_versions[policy.id] = policy.version
        self._flush_history(policy)

    def list(
        self, *, customer_id: str | None, status: PolicyStatus | None, limit: int, offset: int
    ) -> tuple[list[Policy], int]:
        query = select(PolicyRow)
        count = select(func.count()).select_from(PolicyRow)
        if customer_id is not None:
            query, count = (
                query.where(PolicyRow.customer_id == customer_id),
                count.where(PolicyRow.customer_id == customer_id),
            )
        if status is not None:
            query, count = query.where(PolicyRow.status == status.value), count.where(PolicyRow.status == status.value)
        total = self._s.scalar(count) or 0
        rows = self._s.scalars(query.order_by(PolicyRow.created_at.desc(), PolicyRow.id).limit(limit).offset(offset))
        return [self._to_entity(r) for r in rows], total

    def find_active_by_registration(self, registration_number: str) -> list[Policy]:
        rows = self._s.scalars(
            select(PolicyRow).where(
                PolicyRow.registration_number == registration_number, PolicyRow.status == PolicyStatus.ACTIVE.value
            )
        )
        return [self._to_entity(r) for r in rows]

    def due_for_expiry(self, today: date, *, customer_id: str | None, limit: int) -> list[Policy]:
        query = select(PolicyRow).where(PolicyRow.status == PolicyStatus.ACTIVE.value, PolicyRow.end_date < today)
        if customer_id is not None:
            query = query.where(PolicyRow.customer_id == customer_id)
        return [self._to_entity(r) for r in self._s.scalars(query.order_by(PolicyRow.end_date).limit(limit))]

    def history(self, policy_id: str) -> list[HistoryEntry]:
        rows = self._s.scalars(
            select(PolicyHistoryRow).where(PolicyHistoryRow.policy_id == policy_id).order_by(PolicyHistoryRow.id)
        )
        return [
            HistoryEntry(
                policy_id=r.policy_id,
                action=PolicyAction(r.action),
                from_status=PolicyStatus(r.from_status) if r.from_status else None,
                to_status=PolicyStatus(r.to_status),
                actor_id=r.actor_id,
                occurred_at=r.occurred_at,
                reason=r.reason,
            )
            for r in rows
        ]


class SqlCustomerStatusRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def is_deactivated(self, customer_id: str) -> bool:
        return self._s.get(DeactivatedCustomerRow, customer_id) is not None

    def mark_deactivated(self, customer_id: str, at: datetime) -> None:
        if not self.is_deactivated(customer_id):
            self._s.add(DeactivatedCustomerRow(customer_id=customer_id, deactivated_at=at))


class SqlProcessedEventRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def exists(self, event_id: str) -> bool:
        return self._s.get(ProcessedEventRow, event_id) is not None

    def add(self, event_id: str, event_type: str, at: datetime) -> None:
        self._s.add(ProcessedEventRow(event_id=event_id, event_type=event_type, processed_at=at))


class SqlUnitOfWork(SqlUnitOfWorkBase):
    outbox_model = OutboxEventRow

    def _bind(self, session: Session) -> None:
        self.quotes = SqlQuoteRepository(session)
        self.policies = SqlPolicyRepository(session)
        self.customers = SqlCustomerStatusRepository(session)
        self.processed_events = SqlProcessedEventRepository(session)

    def _translate_integrity_error(self, exc: IntegrityError) -> Exception | None:
        if "policies.quote_id" in str(exc.orig):
            return QuoteAlreadyUsed()  # two concurrent purchases with one quote
        return None
