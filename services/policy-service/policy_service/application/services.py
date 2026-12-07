"""Use cases for policy-service. Every public method is one transaction."""

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta

from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role
from policy_service import SERVICE_NAME
from policy_service.application.dto import CreateQuoteCommand, LifecyclePolicy, Page, PurchaseCommand
from policy_service.application.ports import Clock, CustomerKycGateway, UnitOfWork
from policy_service.domain.entities import (
    HistoryEntry,
    Policy,
    PolicyAction,
    PolicyStatus,
    Quote,
    new_id,
    new_policy_number,
)
from policy_service.domain.errors import (
    CustomerDeactivated,
    InvalidStartDate,
    KycRequired,
    PolicyNotFound,
    QuoteNotFound,
    VehicleAlreadyInsured,
)
from policy_service.domain.pricing import PolicyType, calculate_premium, sum_insured_for
from policy_service.domain.rules import business_date, term_end

logger = logging.getLogger(__name__)
SWEEP_BATCH = 500
STAFF = (Role.ADJUSTER, Role.ADMIN)


class PolicyApplicationService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        clock: Clock,
        lifecycle: LifecyclePolicy | None = None,
        kyc: CustomerKycGateway | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._kyc = kyc
        self._clock = clock
        self._cfg = lifecycle or LifecyclePolicy()

    def _now(self) -> tuple[datetime, date]:
        now = self._clock()
        return now, business_date(now)

    # ------------------------------------------------------------------ quotes & purchase
    def create_quote(self, principal: Principal, cmd: CreateQuoteCommand) -> Quote:
        """FR-POL-01. POL-BR-01..05, 08."""
        now, today = self._now()
        with self._uow_factory() as uow:
            self._ensure_customer_active(uow, principal.subject)
            premium = calculate_premium(
                cmd.policy_type, cmd.vehicle.vehicle_type, cmd.vehicle.engine_cc, cmd.vehicle.age_on(today), cmd.idv
            )
            quote = Quote(
                id=new_id(),
                customer_id=principal.subject,
                policy_type=cmd.policy_type,
                vehicle=cmd.vehicle,
                idv=cmd.idv if cmd.policy_type is PolicyType.COMPREHENSIVE else None,
                sum_insured=sum_insured_for(cmd.policy_type, cmd.idv),
                premium=premium,
                valid_until=now + timedelta(days=self._cfg.quote_validity_days),
                created_at=now,
            )
            uow.quotes.add(quote)
            uow.commit()
        logger.info("quote created", extra={"quote_id": quote.id, "total_premium": str(premium.total_premium)})
        return quote

    def purchase(self, principal: Principal, cmd: PurchaseCommand) -> Policy:
        """FR-POL-02. POL-BR-05..08, 17, 18, 27."""
        self._ensure_kyc_verified(principal.subject)
        now, today = self._now()
        start = cmd.start_date or today
        if not today <= start <= today + timedelta(days=self._cfg.max_start_delay_days):
            raise InvalidStartDate(self._cfg.max_start_delay_days)
        with self._uow_factory() as uow:
            self._ensure_customer_active(uow, principal.subject)
            quote = uow.quotes.get(cmd.quote_id)
            if quote is None or quote.customer_id != principal.subject:
                raise QuoteNotFound()
            policy_id = new_id()
            quote.consume(now, policy_id)
            self._ensure_vehicle_free(uow, quote.vehicle.registration_number, today, now, exclude_id=None)
            policy = Policy(
                id=policy_id,
                policy_number=new_policy_number(today),
                customer_id=principal.subject,
                quote_id=quote.id,
                policy_type=quote.policy_type,
                vehicle=quote.vehicle,
                idv=quote.idv,
                sum_insured=quote.sum_insured,
                premium=quote.premium,
                inception_date=start,
                start_date=start,
                end_date=term_end(start),
                created_at=now,
                updated_at=now,
            )
            policy.pending_history.append(
                HistoryEntry(policy.id, PolicyAction.PURCHASED, None, PolicyStatus.ACTIVE, principal.subject, now)
            )
            uow.quotes.save(quote)
            uow.policies.add(policy)
            uow.add_event(
                self._event(
                    "policy.purchased",
                    policy,
                    now,
                    {
                        "start_date": policy.start_date.isoformat(),
                        "end_date": policy.end_date.isoformat(),
                        "sum_insured": str(policy.sum_insured),
                        "policy_type": policy.policy_type.value,
                    },
                )
            )
            uow.commit()
        logger.info("policy purchased", extra={"event": "policy.purchased", "policy_id": policy.id})
        return policy

    # ------------------------------------------------------------------ reads
    def list_policies(
        self, principal: Principal, *, status: PolicyStatus | None, customer_id: str | None, limit: int, offset: int
    ) -> Page[Policy]:
        """FR-POL-03. Customers see only their own policies (POL-BR-15)."""
        scope = principal.subject if principal.role is Role.CUSTOMER else customer_id
        now, today = self._now()
        with self._uow_factory() as uow:
            self._sweep(uow, today, now, customer_id=scope)  # read-repair before filtering by status
            uow.commit()
            items, total = uow.policies.list(customer_id=scope, status=status, limit=limit, offset=offset)
        return Page(items, total, limit, offset)

    def get_policy(self, principal: Principal, policy_id: str) -> Policy:
        now, today = self._now()
        with self._uow_factory() as uow:
            policy = self._load_for(uow, principal, policy_id, today, now)
            uow.commit()
            return policy

    def get_history(self, principal: Principal, policy_id: str) -> list[HistoryEntry]:
        """NFR-08 audit trail."""
        now, today = self._now()
        with self._uow_factory() as uow:
            self._load_for(uow, principal, policy_id, today, now)
            uow.commit()
            return uow.policies.history(policy_id)

    def get_internal(self, policy_id: str) -> Policy:
        """POL-BR-16: effective status for claim-service."""
        now, today = self._now()
        with self._uow_factory() as uow:
            policy = uow.policies.get(policy_id)
            if policy is None:
                raise PolicyNotFound()
            self._repair(uow, policy, today, now)
            uow.commit()
            return policy

    # ------------------------------------------------------------------ lifecycle
    def renew(self, principal: Principal, policy_id: str) -> Policy:
        """FR-POL-04. POL-BR-10..13, 27; BR-03 via Policy.check_renewable."""
        if principal.role is Role.CUSTOMER:  # renew is owner-only, so the caller is the policy holder
            self._ensure_kyc_verified(principal.subject)
        now, today = self._now()
        with self._uow_factory() as uow:
            policy = self._load_for(uow, principal, policy_id, today, now, owner_only=True)
            self._ensure_customer_active(uow, policy.customer_id)
            new_start = policy.check_renewable(today, self._cfg.renewal_window_days, self._cfg.renewal_grace_days)
            if policy.status is PolicyStatus.EXPIRED:
                self._ensure_vehicle_free(uow, policy.vehicle.registration_number, today, now, exclude_id=policy.id)
            premium = calculate_premium(
                policy.policy_type,
                policy.vehicle.vehicle_type,
                policy.vehicle.engine_cc,
                policy.vehicle.age_on(new_start),
                policy.idv,
            )
            policy.renew(new_start, premium, principal.subject, now)
            uow.policies.save(policy)
            uow.add_event(
                self._event(
                    "policy.renewed",
                    policy,
                    now,
                    {
                        "new_start_date": policy.start_date.isoformat(),
                        "new_end_date": policy.end_date.isoformat(),
                        "term_number": policy.term_number,
                    },
                )
            )
            uow.commit()
        logger.info(
            "policy renewed",
            extra={"event": "policy.renewed", "policy_id": policy.id, "term_number": policy.term_number},
        )
        return policy

    def cancel(self, principal: Principal, policy_id: str, reason: str) -> Policy:
        """FR-POL-05. POL-BR-14, 15."""
        now, today = self._now()
        with self._uow_factory() as uow:
            policy = self._load_for(uow, principal, policy_id, today, now, owner_or_admin=True)
            policy.cancel(reason, principal.subject, now)
            uow.policies.save(policy)
            uow.add_event(self._event("policy.cancelled", policy, now, {"reason": reason}))
            uow.commit()
        logger.info(
            "policy cancelled",
            extra={"event": "policy.cancelled", "policy_id": policy.id, "actor_id": principal.subject},
        )
        return policy

    def expire_due_policies(self) -> int:
        """FR-POL-06 sweep job."""
        now, today = self._now()
        total = 0
        while True:
            with self._uow_factory() as uow:
                count = self._sweep(uow, today, now, customer_id=None)
                uow.commit()
            total += count
            if count < SWEEP_BATCH:
                break
        if total:
            logger.info("expiry sweep completed", extra={"expired": total})
        return total

    # ------------------------------------------------------------------ events consumed
    def handle_customer_deactivated(self, event: EventEnvelope) -> bool:
        """POL-BR-08 projection; POL-BR-19 idempotent. Returns False for duplicates."""
        with self._uow_factory() as uow:
            if uow.processed_events.exists(event.event_id):
                logger.info("duplicate event ignored", extra={"event_id": event.event_id})
                return False
            uow.customers.mark_deactivated(event.data["customer_id"], event.occurred_at)
            uow.processed_events.add(event.event_id, event.event_type, self._clock())
            uow.commit()
        logger.info("customer deactivation recorded", extra={"customer_id": event.data["customer_id"]})
        return True

    # ------------------------------------------------------------------ helpers
    def _event(self, event_type: str, policy: Policy, now: datetime, extra: dict) -> EventEnvelope:
        data = {"policy_id": policy.id, "customer_id": policy.customer_id, "policy_number": policy.policy_number}
        return EventEnvelope.create(event_type, SERVICE_NAME, data | extra, occurred_at=now)

    def _repair(self, uow: UnitOfWork, policy: Policy, today: date, now: datetime) -> None:
        """POL-BR-09 read-repair: persist expiry + emit policy.expired exactly once."""
        if policy.expire_if_due(today, now):
            uow.policies.save(policy)
            uow.add_event(self._event("policy.expired", policy, now, {"end_date": policy.end_date.isoformat()}))
            logger.info("policy expired", extra={"event": "policy.expired", "policy_id": policy.id})

    def _sweep(self, uow: UnitOfWork, today: date, now: datetime, *, customer_id: str | None) -> int:
        due = uow.policies.due_for_expiry(today, customer_id=customer_id, limit=SWEEP_BATCH)
        for policy in due:
            self._repair(uow, policy, today, now)
        return len(due)

    def _load_for(
        self,
        uow: UnitOfWork,
        principal: Principal,
        policy_id: str,
        today: date,
        now: datetime,
        *,
        owner_only: bool = False,
        owner_or_admin: bool = False,
    ) -> Policy:
        """Load with authorisation (POL-BR-15, IDOR -> 404) and read-repair."""
        policy = uow.policies.get(policy_id)
        if policy is None:
            raise PolicyNotFound()
        is_owner = principal.role is Role.CUSTOMER and policy.customer_id == principal.subject
        if owner_only:
            allowed = is_owner
        elif owner_or_admin:
            allowed = is_owner or principal.role is Role.ADMIN
        else:
            allowed = is_owner or principal.role in STAFF
        if not allowed:
            raise PolicyNotFound()
        self._repair(uow, policy, today, now)
        return policy

    @staticmethod
    def _ensure_customer_active(uow: UnitOfWork, customer_id: str) -> None:
        if uow.customers.is_deactivated(customer_id):
            raise CustomerDeactivated()

    def _ensure_kyc_verified(self, customer_id: str) -> None:
        """POL-BR-27: synchronous, outside the transaction; an unreachable customer-service fails closed."""
        if self._kyc is None:
            raise RuntimeError("KYC check needs a CustomerKycGateway")
        if self._kyc.kyc_status(customer_id) != "VERIFIED":
            logger.info("purchase blocked: kyc not verified", extra={"customer_id": customer_id})
            raise KycRequired()

    def _ensure_vehicle_free(
        self, uow: UnitOfWork, registration: str, today: date, now: datetime, *, exclude_id: str | None
    ) -> None:
        """POL-BR-07, after read-repair of any candidate that has actually expired."""
        for other in uow.policies.find_active_by_registration(registration):
            if other.id == exclude_id:
                continue
            self._repair(uow, other, today, now)
            if other.status is PolicyStatus.ACTIVE:
                raise VehicleAlreadyInsured()
