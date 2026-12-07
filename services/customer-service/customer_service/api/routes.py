"""HTTP routes — thin adapters over the application service (specs/api-spec.md)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from customer_service import SERVICE_NAME
from customer_service.api.schemas import (
    ChangePasswordRequest,
    CreateStaffRequest,
    CustomerPage,
    CustomerResponse,
    HealthResponse,
    InternalCustomerResponse,
    KycRequest,
    KycResponse,
    LoginRequest,
    ProblemDetail,
    RegisterCustomerRequest,
    StaffResponse,
    TokenResponse,
    UpdateCustomerRequest,
)
from customer_service.application.dto import (
    CreateStaffCommand,
    RegisterCustomerCommand,
    SubmitKycCommand,
    UpdateCustomerCommand,
)
from customer_service.application.services import CustomerApplicationService
from customer_service.domain.entities import AccountStatus
from insurance_shared.security.fastapi_auth import get_current_principal, require_roles
from insurance_shared.security.principal import Principal, Role


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> CustomerApplicationService:
    return request.app.state.customer_service


Service = Annotated[CustomerApplicationService, Depends(get_service)]
CustomerPrincipal = Annotated[Principal, Depends(require_roles(Role.CUSTOMER))]
AnyPrincipal = Annotated[Principal, Depends(get_current_principal)]
AdminPrincipal = Annotated[Principal, Depends(require_roles(Role.ADMIN))]
ReaderPrincipal = Annotated[Principal, Depends(require_roles(Role.CUSTOMER, Role.ADJUSTER, Role.ADMIN))]
SystemPrincipal = Annotated[Principal, Depends(require_roles(Role.SYSTEM))]

customers = APIRouter(prefix="/api/v1/customers", tags=["customers"])
auth = APIRouter(prefix="/api/v1/auth", tags=["auth"])
staff = APIRouter(prefix="/api/v1/staff", tags=["staff"])
internal = APIRouter(prefix="/internal", tags=["internal"])
health = APIRouter(tags=["health"])


@customers.post(
    "",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a customer (FR-CUS-01)",
    responses=_problem(409, 422),
)
def register_customer(body: RegisterCustomerRequest, service: Service, response: Response) -> CustomerResponse:
    view = service.register_customer(
        RegisterCustomerCommand(
            full_name=body.full_name,
            email=str(body.email),
            phone=body.phone,
            date_of_birth=body.date_of_birth,
            password=body.password,
            address=body.address.to_domain(),
        )
    )
    response.headers["Location"] = f"/api/v1/customers/{view.profile.id}"
    return CustomerResponse.from_view(view)


@auth.post(
    "/token",
    response_model=TokenResponse,
    summary="Log in and obtain a JWT (FR-CUS-02)",
    responses=_problem(401, 403, 422),
)
def login(body: LoginRequest, service: Service) -> TokenResponse:
    result = service.authenticate(body.email, body.password)
    return TokenResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        account_id=result.account_id,
        role=str(result.role),
    )


@customers.get(
    "/me", response_model=CustomerResponse, summary="Get own profile (FR-CUS-03)", responses=_problem(401, 403)
)
def get_me(principal: CustomerPrincipal, service: Service) -> CustomerResponse:
    return CustomerResponse.from_view(service.get_own_profile(principal))


@customers.patch(
    "/me",
    response_model=CustomerResponse,
    summary="Update own profile (FR-CUS-03)",
    responses=_problem(401, 403, 409, 422),
)
def update_me(body: UpdateCustomerRequest, principal: CustomerPrincipal, service: Service) -> CustomerResponse:
    view = service.update_own_profile(
        principal,
        UpdateCustomerCommand(
            full_name=body.full_name,
            phone=body.phone,
            address=body.address.to_domain() if body.address else None,
        ),
    )
    return CustomerResponse.from_view(view)


@customers.post(
    "/me/password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change own password (FR-CUS-04)",
    responses=_problem(400, 401, 403, 422),
)
def change_password(body: ChangePasswordRequest, principal: AnyPrincipal, service: Service) -> Response:
    service.change_password(principal, body.current_password, body.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@customers.get(
    "/me/kyc",
    response_model=KycResponse,
    summary="Get own KYC status (FR-CUS-06, CUS-BR-25)",
    responses=_problem(401, 403),
)
def get_my_kyc(principal: CustomerPrincipal, service: Service) -> KycResponse:
    return KycResponse.from_record(service.get_own_kyc(principal))


@customers.post(
    "/me/kyc",
    response_model=KycResponse,
    summary="Submit KYC, verified automatically (FR-CUS-06, CUS-BR-21-24)",
    responses=_problem(401, 403, 409, 422, 429),
)
def submit_my_kyc(body: KycRequest, principal: CustomerPrincipal, service: Service) -> KycResponse:
    command = SubmitKycCommand(
        pan=body.pan, aadhaar_number=body.aadhaar_number, name_on_id=body.name_on_id, date_of_birth=body.date_of_birth
    )
    return KycResponse.from_record(service.submit_kyc(principal, command))


@customers.get(
    "",
    response_model=CustomerPage,
    summary="List customers (ADMIN, FR-CUS-05)",
    responses=_problem(401, 403, 422),
)
def list_customers(
    _: AdminPrincipal,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[Literal["ACTIVE", "DEACTIVATED"] | None, Query(alias="status")] = None,
) -> CustomerPage:
    page = service.list_customers(
        limit=limit, offset=offset, status=AccountStatus(status_filter) if status_filter else None
    )
    return CustomerPage(
        items=[CustomerResponse.from_view(v) for v in page.items], total=page.total, limit=limit, offset=offset
    )


@customers.get(
    "/{customer_id}",
    response_model=CustomerResponse,
    summary="Get a customer (self, ADJUSTER, ADMIN)",
    responses=_problem(401, 403, 404),
)
def get_customer(customer_id: str, principal: ReaderPrincipal, service: Service) -> CustomerResponse:
    return CustomerResponse.from_view(service.get_customer(principal, customer_id))


@customers.post(
    "/{customer_id}/deactivate",
    response_model=CustomerResponse,
    summary="Deactivate a customer (ADMIN)",
    responses=_problem(401, 403, 404, 409),
)
def deactivate_customer(customer_id: str, principal: AdminPrincipal, service: Service) -> CustomerResponse:
    return CustomerResponse.from_view(service.deactivate_customer(principal, customer_id))


@staff.post(
    "",
    response_model=StaffResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a staff account (ADMIN)",
    responses=_problem(401, 403, 409, 422),
)
def create_staff(body: CreateStaffRequest, _: AdminPrincipal, service: Service) -> StaffResponse:
    account = service.create_staff(
        CreateStaffCommand(
            display_name=body.display_name, email=str(body.email), password=body.password, role=Role(body.role)
        )
    )
    return StaffResponse.from_account(account)


@internal.get(
    "/customers/{customer_id}",
    response_model=InternalCustomerResponse,
    summary="Customer status lookup for claim-service (SYSTEM, CUS-BR-20)",
    responses=_problem(401, 403, 404),
)
def internal_get_customer(customer_id: str, _: SystemPrincipal, service: Service) -> InternalCustomerResponse:
    return InternalCustomerResponse.from_view(service.get_internal(customer_id))


@health.get("/health", response_model=HealthResponse, summary="Liveness probe")
def liveness() -> HealthResponse:
    return HealthResponse(status="ok", service=SERVICE_NAME)


@health.get(
    "/ready", response_model=HealthResponse, summary="Readiness probe", responses={503: {"model": HealthResponse}}
)
def readiness(request: Request) -> HealthResponse | JSONResponse:
    try:
        with request.app.state.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001 - any DB failure means "not ready"
        return JSONResponse({"status": "unavailable", "service": SERVICE_NAME}, status_code=503)
    return HealthResponse(status="ready", service=SERVICE_NAME)
