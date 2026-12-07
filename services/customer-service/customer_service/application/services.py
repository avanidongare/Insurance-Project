"""Use cases for customer-service. Every public method is one transaction."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from customer_service import SERVICE_NAME
from customer_service.application.dto import (
    CreateStaffCommand,
    CustomerView,
    LoginResult,
    Page,
    RegisterCustomerCommand,
    SubmitKycCommand,
    UpdateCustomerCommand,
)
from customer_service.application.ports import (
    Clock,
    IdentityHasher,
    PasswordHasherPort,
    TokenIssuerPort,
    UnitOfWork,
)
from customer_service.domain.entities import Account, AccountStatus, CustomerProfile, new_id
from customer_service.domain.errors import (
    AccountDeactivated,
    CannotDeactivateSelf,
    CustomerNotFound,
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidCurrentPassword,
    KycAlreadyVerified,
    KycAttemptsExceeded,
    KycIdentityInUse,
    KycNameLocked,
    KycVerificationFailed,
    PasswordReuse,
)
from customer_service.domain.kyc import KycRecord, kyc_failures, normalize_aadhaar, normalize_pan
from customer_service.domain.rules import normalize_email, validate_date_of_birth, validate_password_policy
from insurance_shared.errors import ValidationFailed
from insurance_shared.messaging.envelope import EventEnvelope
from insurance_shared.security.principal import Principal, Role

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SecurityPolicy:
    max_failed_attempts: int = 5
    lockout: timedelta = timedelta(minutes=15)


class CustomerApplicationService:
    def __init__(
        self,
        uow_factory: Callable[[], UnitOfWork],
        hasher: PasswordHasherPort,
        tokens: TokenIssuerPort,
        clock: Clock,
        policy: SecurityPolicy | None = None,
        identity_hasher: IdentityHasher | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._identity_hasher = identity_hasher
        self._hasher = hasher
        self._tokens = tokens
        self._clock = clock
        self._policy = policy or SecurityPolicy()
        # Used to equalise timing for unknown emails (CUS-BR-09).
        self._dummy_hash = hasher.hash("Dummy-password-0")

    # ------------------------------------------------------------------ registration / auth
    def register_customer(self, cmd: RegisterCustomerCommand) -> CustomerView:
        """FR-CUS-01. Enforces CUS-BR-01, 03, 04, 15, 17."""
        now = self._clock()
        email = normalize_email(cmd.email)
        validate_date_of_birth(cmd.date_of_birth, now.date())
        validate_password_policy(cmd.password)
        with self._uow_factory() as uow:
            if uow.accounts.get_by_email(email) is not None:
                raise EmailAlreadyRegistered()
            account = Account(
                id=new_id(),
                email=email,
                password_hash=self._hasher.hash(cmd.password),
                role=Role.CUSTOMER,
                display_name=cmd.full_name,
                created_at=now,
                updated_at=now,
            )
            profile = CustomerProfile(
                id=account.id,
                full_name=cmd.full_name,
                phone=cmd.phone,
                date_of_birth=cmd.date_of_birth,
                address=cmd.address,
                created_at=now,
                updated_at=now,
            )
            uow.accounts.add(account)
            uow.customers.add(profile)
            uow.add_event(
                EventEnvelope.create(
                    "customer.registered",
                    SERVICE_NAME,
                    {"customer_id": account.id, "full_name": profile.full_name, "email": account.email},
                    occurred_at=now,
                )
            )
            uow.commit()
        logger.info("customer registered", extra={"event": "customer.registered", "customer_id": account.id})
        return CustomerView(profile, account)

    def authenticate(self, email: str, password: str) -> LoginResult:
        """FR-CUS-02. Enforces CUS-BR-08, 09, 10, 18."""
        now = self._clock()
        with self._uow_factory() as uow:
            account = uow.accounts.get_by_email(normalize_email(email))
            if account is None:
                self._hasher.verify(password, self._dummy_hash)
                logger.warning("login failed", extra={"reason": "unknown_account"})
                raise InvalidCredentials()
            if account.is_locked(now):
                logger.warning("login failed", extra={"reason": "locked", "account_id": account.id})
                raise InvalidCredentials()
            if not self._hasher.verify(password, account.password_hash):
                account.register_failed_login(now, self._policy.max_failed_attempts, self._policy.lockout)
                uow.accounts.save(account)
                uow.commit()
                logger.warning(
                    "login failed",
                    extra={
                        "reason": "bad_password",
                        "account_id": account.id,
                        "failed_attempts": account.failed_login_attempts,
                        "locked": account.is_locked(now),
                    },
                )
                raise InvalidCredentials()
            if not account.is_active:
                raise AccountDeactivated()
            account.register_successful_login(now)
            uow.accounts.save(account)
            uow.commit()
        issued = self._tokens.issue(account.id, account.role, now=now)
        logger.info("login succeeded", extra={"account_id": account.id, "role": str(account.role)})
        return LoginResult(issued.access_token, issued.expires_in, account.id, account.role)

    # ------------------------------------------------------------------ self-service
    def get_own_profile(self, principal: Principal) -> CustomerView:
        """FR-CUS-03, CUS-BR-10."""
        with self._uow_factory() as uow:
            return self._load_own(uow, principal)

    def update_own_profile(self, principal: Principal, cmd: UpdateCustomerCommand) -> CustomerView:
        """FR-CUS-03. Enforces CUS-BR-02 (email absent from command), CUS-BR-16, CUS-BR-17."""
        if cmd.full_name is None and cmd.phone is None and cmd.address is None:
            raise ValidationFailed("At least one field must be provided.")
        now = self._clock()
        with self._uow_factory() as uow:
            view = self._load_own(uow, principal)
            if (
                cmd.full_name is not None
                and view.kyc is not None
                and view.kyc.is_verified
                and cmd.full_name != view.profile.full_name
            ):
                raise KycNameLocked()  # CUS-BR-24: the name is bound to the verified ID
            changed = view.profile.apply_update(now, full_name=cmd.full_name, phone=cmd.phone, address=cmd.address)
            if changed:
                if "full_name" in changed:
                    view.account.display_name = view.profile.full_name
                    view.account.updated_at = now
                    uow.accounts.save(view.account)
                uow.customers.save(view.profile)
                uow.add_event(
                    EventEnvelope.create(
                        "customer.updated",
                        SERVICE_NAME,
                        {"customer_id": view.profile.id, "changed_fields": changed},
                        occurred_at=now,
                    )
                )
                uow.commit()
                logger.info(
                    "customer updated",
                    extra={"event": "customer.updated", "customer_id": view.profile.id, "changed_fields": changed},
                )
            return view

    def change_password(self, principal: Principal, current_password: str, new_password: str) -> None:
        """FR-CUS-04, CUS-BR-14."""
        now = self._clock()
        with self._uow_factory() as uow:
            account = uow.accounts.get(principal.subject)
            if account is None:
                raise InvalidCredentials()
            if not account.is_active:
                raise AccountDeactivated()
            if not self._hasher.verify(current_password, account.password_hash):
                raise InvalidCurrentPassword()
            validate_password_policy(new_password)
            if new_password == current_password:
                raise PasswordReuse()
            account.change_password_hash(self._hasher.hash(new_password), now)
            uow.accounts.save(account)
            uow.commit()
        logger.info("password changed", extra={"account_id": principal.subject})

    # ------------------------------------------------------------------ KYC (FR-CUS-06)
    def get_own_kyc(self, principal: Principal) -> KycRecord:
        """CUS-BR-25."""
        with self._uow_factory() as uow:
            view = self._load_own(uow, principal)
        return view.kyc or KycRecord(customer_id=view.profile.id)

    def submit_kyc(self, principal: Principal, cmd: SubmitKycCommand) -> KycRecord:
        """CUS-BR-21…24: automatic verification; a failed attempt is stored, then reported per field."""
        if self._identity_hasher is None:
            raise RuntimeError("KYC needs an IdentityHasher")
        now = self._clock()
        pan, aadhaar = normalize_pan(cmd.pan), normalize_aadhaar(cmd.aadhaar_number)
        with self._uow_factory() as uow:
            view = self._load_own(uow, principal)
            record = view.kyc or KycRecord(customer_id=view.profile.id)
            if record.is_verified:
                raise KycAlreadyVerified()
            if record.attempts_exhausted(now):
                raise KycAttemptsExceeded()
            failures = kyc_failures(
                pan=pan,
                aadhaar=aadhaar,
                name_on_id=cmd.name_on_id,
                date_of_birth=cmd.date_of_birth,
                profile_name=view.profile.full_name,
                profile_dob=view.profile.date_of_birth,
            )
            if not failures:
                pan_digest = self._identity_hasher.digest("pan", pan)
                aadhaar_digest = self._identity_hasher.digest("aadhaar", aadhaar)
                if uow.kyc.verified_identity_exists(
                    pan_digest=pan_digest, aadhaar_digest=aadhaar_digest, exclude_customer_id=record.customer_id
                ):
                    raise KycIdentityInUse()  # CUS-BR-23
                record.verify(now, pan=pan, aadhaar=aadhaar, pan_digest=pan_digest, aadhaar_digest=aadhaar_digest)
                uow.kyc.save(record)
                uow.add_event(
                    EventEnvelope.create(
                        "customer.kyc_verified", SERVICE_NAME, {"customer_id": record.customer_id}, occurred_at=now
                    )
                )
                uow.commit()
                logger.info("kyc verified", extra={"event": "customer.kyc_verified", "customer_id": record.customer_id})
                return record
            record.register_failure(now, [f.code for f in failures])
            uow.kyc.save(record)
            uow.commit()
        logger.warning(
            "kyc verification failed",
            extra={
                "customer_id": record.customer_id,
                "reasons": record.failure_reasons,
                "attempt": record.failed_attempts,
            },
        )
        raise KycVerificationFailed([{"loc": ["body", f.field], "msg": f.message, "type": f.code} for f in failures])

    # ------------------------------------------------------------------ staff / admin
    def get_customer(self, principal: Principal, customer_id: str) -> CustomerView:
        """CUS-BR-11: customers see only themselves (IDOR -> 404)."""
        if principal.role is Role.CUSTOMER and principal.subject != customer_id:
            raise CustomerNotFound()
        with self._uow_factory() as uow:
            return self._load(uow, customer_id)

    def get_internal(self, customer_id: str) -> CustomerView:
        """CUS-BR-20: SYSTEM lookup (role enforced at the API boundary); the response exposes status and tenure only."""
        with self._uow_factory() as uow:
            return self._load(uow, customer_id)

    def list_customers(self, *, limit: int, offset: int, status: AccountStatus | None) -> Page[CustomerView]:
        """FR-CUS-05 (ADMIN only — enforced at the API boundary and re-checked by role there)."""
        with self._uow_factory() as uow:
            rows, total = uow.customers.list(limit=limit, offset=offset, status=status)
            views = [CustomerView(p, a, uow.kyc.get(p.id)) for p, a in rows]
        return Page(views, total, limit, offset)

    def deactivate_customer(self, principal: Principal, customer_id: str) -> CustomerView:
        """CUS-BR-10, CUS-BR-13."""
        if principal.subject == customer_id:
            raise CannotDeactivateSelf()
        now = self._clock()
        with self._uow_factory() as uow:
            view = self._load(uow, customer_id)
            view.account.deactivate(now)
            uow.accounts.save(view.account)
            uow.add_event(
                EventEnvelope.create(
                    "customer.deactivated", SERVICE_NAME, {"customer_id": customer_id}, occurred_at=now
                )
            )
            uow.commit()
        logger.info(
            "customer deactivated",
            extra={"event": "customer.deactivated", "customer_id": customer_id, "actor_id": principal.subject},
        )
        return view

    def create_staff(self, cmd: CreateStaffCommand) -> Account:
        """CUS-BR-12, CUS-BR-15."""
        if cmd.role not in (Role.ADJUSTER, Role.ADMIN):
            raise ValidationFailed("role must be ADJUSTER or ADMIN.")
        validate_password_policy(cmd.password)
        now = self._clock()
        email = normalize_email(cmd.email)
        with self._uow_factory() as uow:
            if uow.accounts.get_by_email(email) is not None:
                raise EmailAlreadyRegistered()
            account = Account(
                id=new_id(),
                email=email,
                password_hash=self._hasher.hash(cmd.password),
                role=cmd.role,
                display_name=cmd.display_name,
                created_at=now,
                updated_at=now,
            )
            uow.accounts.add(account)
            uow.commit()
        logger.info("staff account created", extra={"account_id": account.id, "role": str(account.role)})
        return account

    def ensure_bootstrap_admin(self, email: str, password: str) -> bool:
        """CUS-BR-15: idempotently create the bootstrap admin. Returns True if created."""
        with self._uow_factory() as uow:
            if uow.accounts.get_by_email(normalize_email(email)) is not None:
                return False
        self.create_staff(CreateStaffCommand("Platform Administrator", email, password, Role.ADMIN))
        return True

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _load(uow: UnitOfWork, customer_id: str) -> CustomerView:
        profile = uow.customers.get(customer_id)
        account = uow.accounts.get(customer_id) if profile else None
        if profile is None or account is None:
            raise CustomerNotFound()
        return CustomerView(profile, account, uow.kyc.get(customer_id))

    def _load_own(self, uow: UnitOfWork, principal: Principal) -> CustomerView:
        view = self._load(uow, principal.subject)
        if view.account.status is AccountStatus.DEACTIVATED:
            raise AccountDeactivated()
        return view
