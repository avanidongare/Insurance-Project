"""Request/response models — specs/api-spec.md."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from customer_service.application.dto import CustomerView
from customer_service.domain.entities import Account, Address
from customer_service.domain.kyc import KycRecord
from customer_service.domain.rules import (
    normalize_full_name,
    normalize_phone,
    validate_password_policy,
    validate_pincode,
)
from insurance_shared.clock import business_date

FullName = Annotated[str, Field(max_length=200), AfterValidator(normalize_full_name)]
Phone = Annotated[str, Field(max_length=20), AfterValidator(normalize_phone)]
Password = Annotated[str, Field(max_length=128), AfterValidator(validate_password_policy)]
Pincode = Annotated[str, Field(max_length=6), AfterValidator(validate_pincode)]
Text200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text100 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Email = Annotated[EmailStr, Field(max_length=254)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")  # mass-assignment protection (SEC-05)


class AddressIn(_Request):
    line1: Text200
    line2: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    city: Text100
    state: Text100
    pincode: Pincode

    def to_domain(self) -> Address:
        return Address(
            line1=self.line1, line2=self.line2 or None, city=self.city, state=self.state, pincode=self.pincode
        )


class AddressOut(BaseModel):
    line1: str
    line2: str | None
    city: str
    state: str
    pincode: str


class RegisterCustomerRequest(_Request):
    full_name: FullName
    email: Email
    phone: Phone
    date_of_birth: date
    password: Password
    address: AddressIn


class UpdateCustomerRequest(_Request):
    full_name: FullName | None = None
    phone: Phone | None = None
    address: AddressIn | None = None


class LoginRequest(_Request):
    email: Annotated[str, StringConstraints(min_length=3, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - OAuth2 token type, not a secret
    expires_in: int
    account_id: str
    role: str


class ChangePasswordRequest(_Request):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    new_password: Password


class CreateStaffRequest(_Request):
    display_name: FullName
    email: Email
    password: Password
    role: Literal["ADJUSTER", "ADMIN"]


class StaffResponse(BaseModel):
    id: str
    display_name: str
    email: str
    role: str
    status: str
    created_at: datetime

    @classmethod
    def from_account(cls, a: Account) -> "StaffResponse":
        return cls(
            id=a.id,
            display_name=a.display_name,
            email=a.email,
            role=str(a.role),
            status=str(a.status),
            created_at=a.created_at,
        )


class CustomerResponse(BaseModel):
    id: str
    full_name: str
    email: str
    phone: str
    date_of_birth: date
    address: AddressOut
    status: Literal["ACTIVE", "DEACTIVATED"]
    kyc_status: Literal["NOT_STARTED", "VERIFIED", "FAILED"]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_view(cls, view: CustomerView) -> "CustomerResponse":
        p, a = view.profile, view.account
        return cls(
            id=p.id,
            full_name=p.full_name,
            email=a.email,
            phone=p.phone,
            date_of_birth=p.date_of_birth,
            address=AddressOut(
                line1=p.address.line1,
                line2=p.address.line2,
                city=p.address.city,
                state=p.address.state,
                pincode=p.address.pincode,
            ),
            status=str(a.status),  # type: ignore[arg-type]
            kyc_status=str(view.kyc_status),  # type: ignore[arg-type]
            created_at=p.created_at,
            updated_at=max(p.updated_at, a.updated_at),
        )


class CustomerPage(BaseModel):
    items: list[CustomerResponse]
    total: int
    limit: int
    offset: int


class InternalCustomerResponse(BaseModel):
    """CUS-BR-20: the minimum claim-service needs — no name, contact, address or date of birth."""

    customer_id: str
    status: Literal["ACTIVE", "DEACTIVATED"]
    customer_since: date
    kyc_status: Literal["NOT_STARTED", "VERIFIED", "FAILED"]  # CUS-BR-25: for POL-BR-27 / CLM-BR-37

    @classmethod
    def from_view(cls, view: CustomerView) -> "InternalCustomerResponse":
        return cls(
            customer_id=view.profile.id,
            status=view.account.status.value,  # type: ignore[arg-type]
            customer_since=business_date(view.profile.created_at),
            kyc_status=str(view.kyc_status),  # type: ignore[arg-type]
        )


class KycRequest(_Request):
    """CUS-BR-21. Formats are checked by the KYC rules (field-level ``kyc_verification_failed``), not here."""

    pan: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12)]
    aadhaar_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)]
    name_on_id: FullName
    date_of_birth: date


class KycResponse(BaseModel):
    """CUS-BR-25: masked numbers only (SEC-14)."""

    kyc_status: Literal["NOT_STARTED", "VERIFIED", "FAILED"]
    verified_at: datetime | None
    pan_masked: str | None
    aadhaar_masked: str | None
    failure_reasons: list[str]

    @classmethod
    def from_record(cls, r: KycRecord) -> "KycResponse":
        return cls(
            kyc_status=str(r.status),  # type: ignore[arg-type]
            verified_at=r.verified_at,
            pan_masked=r.pan_masked,
            aadhaar_masked=r.aadhaar_masked,
            failure_reasons=list(r.failure_reasons),
        )


class ProblemDetail(BaseModel):
    """RFC 7807 body (documented for OpenAPI / contract tests)."""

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
