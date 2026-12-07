from dataclasses import dataclass
from datetime import date

from customer_service.domain.entities import Account, Address, CustomerProfile
from customer_service.domain.kyc import KycRecord, KycStatus
from insurance_shared.security.principal import Role


@dataclass(frozen=True, slots=True)
class RegisterCustomerCommand:
    full_name: str
    email: str
    phone: str
    date_of_birth: date
    password: str
    address: Address


@dataclass(frozen=True, slots=True)
class UpdateCustomerCommand:
    full_name: str | None = None
    phone: str | None = None
    address: Address | None = None


@dataclass(frozen=True, slots=True)
class CreateStaffCommand:
    display_name: str
    email: str
    password: str
    role: Role


@dataclass(frozen=True, slots=True)
class CustomerView:
    profile: CustomerProfile
    account: Account
    kyc: KycRecord | None = None

    @property
    def kyc_status(self) -> KycStatus:
        return self.kyc.status if self.kyc else KycStatus.NOT_STARTED


@dataclass(frozen=True, slots=True)
class SubmitKycCommand:
    pan: str
    aadhaar_number: str
    name_on_id: str
    date_of_birth: date


@dataclass(frozen=True, slots=True)
class LoginResult:
    access_token: str
    expires_in: int
    account_id: str
    role: Role


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    limit: int
    offset: int
