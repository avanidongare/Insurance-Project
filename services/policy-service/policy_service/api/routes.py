"""HTTP routes — thin adapters over the application service (specs/api-spec.md)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role
from policy_service import SERVICE_NAME
from policy_service.api.schemas import (
    AssistantChatRequest,
    AssistantChatResponse,
    CancelPolicyRequest,
    CreateQuoteRequest,
    ExpiryJobResponse,
    HealthResponse,
    HistoryEntryResponse,
    InternalPolicyResponse,
    PolicyPage,
    PolicyResponse,
    ProblemDetail,
    PurchasePolicyRequest,
    QuoteResponse,
    WordingSearchRequest,
    WordingSearchResponse,
)
from policy_service.application.assistant import AskCommand, PolicyAssistantService
from policy_service.application.dto import CreateQuoteCommand, PurchaseCommand
from policy_service.application.services import PolicyApplicationService
from policy_service.application.wordings import WordingSearchService
from policy_service.domain.entities import PolicyStatus


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> PolicyApplicationService:
    return request.app.state.policy_service


def get_wording_service(request: Request) -> WordingSearchService:
    return request.app.state.wording_service


def get_assistant_service(request: Request) -> PolicyAssistantService:
    return request.app.state.assistant_service


Service = Annotated[PolicyApplicationService, Depends(get_service)]
Assistant = Annotated[PolicyAssistantService, Depends(get_assistant_service)]
Wordings = Annotated[WordingSearchService, Depends(get_wording_service)]
Customer = Annotated[Principal, Depends(require_roles(Role.CUSTOMER))]
Reader = Annotated[Principal, Depends(require_roles(Role.CUSTOMER, Role.ADJUSTER, Role.ADMIN))]
OwnerOrAdmin = Annotated[Principal, Depends(require_roles(Role.CUSTOMER, Role.ADMIN))]
System = Annotated[Principal, Depends(require_roles(Role.SYSTEM))]
SystemOrAdmin = Annotated[Principal, Depends(require_roles(Role.SYSTEM, Role.ADMIN))]

quotes = APIRouter(prefix="/api/v1/quotes", tags=["quotes"])
policies = APIRouter(prefix="/api/v1/policies", tags=["policies"])
assistant = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])
internal = APIRouter(prefix="/internal", tags=["internal"])
health = APIRouter(tags=["health"])


@quotes.post(
    "",
    response_model=QuoteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Get a quote (FR-POL-01)",
    responses=_problem(401, 403, 422),
)
def create_quote(body: CreateQuoteRequest, principal: Customer, service: Service) -> QuoteResponse:
    quote = service.create_quote(
        principal, CreateQuoteCommand(policy_type=body.policy_type, vehicle=body.vehicle.to_domain(), idv=body.idv)
    )
    return QuoteResponse.of(quote)


@policies.post(
    "",
    response_model=PolicyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Purchase a policy from a quote (FR-POL-02)",
    responses=_problem(401, 403, 404, 409, 422),
)
def purchase_policy(
    body: PurchasePolicyRequest, principal: Customer, service: Service, response: Response
) -> PolicyResponse:
    policy = service.purchase(principal, PurchaseCommand(quote_id=body.quote_id, start_date=body.start_date))
    response.headers["Location"] = f"/api/v1/policies/{policy.id}"
    return PolicyResponse.of(policy)


@policies.get("", response_model=PolicyPage, summary="List policies (FR-POL-03)", responses=_problem(401, 403, 422))
def list_policies(
    principal: Reader,
    service: Service,
    status_filter: Annotated[Literal["ACTIVE", "EXPIRED", "CANCELLED"] | None, Query(alias="status")] = None,
    customer_id: Annotated[str | None, Query(max_length=36)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PolicyPage:
    page = service.list_policies(
        principal,
        status=PolicyStatus(status_filter) if status_filter else None,
        customer_id=customer_id,
        limit=limit,
        offset=offset,
    )
    return PolicyPage(items=[PolicyResponse.of(p) for p in page.items], total=page.total, limit=limit, offset=offset)


@policies.get("/{policy_id}", response_model=PolicyResponse, summary="Get a policy", responses=_problem(401, 403, 404))
def get_policy(policy_id: str, principal: Reader, service: Service) -> PolicyResponse:
    return PolicyResponse.of(service.get_policy(principal, policy_id))


@policies.get(
    "/{policy_id}/history",
    response_model=list[HistoryEntryResponse],
    summary="Policy audit history (NFR-08)",
    responses=_problem(401, 403, 404),
)
def get_policy_history(policy_id: str, principal: Reader, service: Service) -> list[HistoryEntryResponse]:
    return [HistoryEntryResponse.of(h) for h in service.get_history(principal, policy_id)]


@policies.post(
    "/{policy_id}/renew",
    response_model=PolicyResponse,
    summary="Renew a policy (FR-POL-04, BR-03)",
    responses=_problem(401, 403, 404, 409, 422),
)
def renew_policy(policy_id: str, principal: Customer, service: Service) -> PolicyResponse:
    return PolicyResponse.of(service.renew(principal, policy_id))


@policies.post(
    "/{policy_id}/cancel",
    response_model=PolicyResponse,
    summary="Cancel a policy (FR-POL-05)",
    responses=_problem(401, 403, 404, 409, 422),
)
def cancel_policy(
    policy_id: str, body: CancelPolicyRequest, principal: OwnerOrAdmin, service: Service
) -> PolicyResponse:
    return PolicyResponse.of(service.cancel(principal, policy_id, body.reason))


@assistant.post(
    "/chat",
    response_model=AssistantChatResponse,
    summary="Ask the policy assistant about the policy wording (RAG, POL-BR-30..34)",
    responses=_problem(403, 404, 422, 503),
)
def assistant_chat(body: AssistantChatRequest, principal: Reader, service: Assistant) -> AssistantChatResponse:
    cmd = AskCommand(
        question=body.question,
        policy_id=body.policy_id,
        policy_type=body.policy_type.value if body.policy_type else None,
        history=tuple(t.to_domain() for t in body.history),
    )
    return AssistantChatResponse.of(service.ask(principal, cmd))


@internal.get(
    "/policies/{policy_id}",
    response_model=InternalPolicyResponse,
    summary="Policy lookup for claim validation (SYSTEM)",
    responses=_problem(401, 403, 404),
)
def internal_get_policy(policy_id: str, _: System, service: Service) -> InternalPolicyResponse:
    return InternalPolicyResponse.of(service.get_internal(policy_id))


@internal.post(
    "/policy-wordings/search",
    response_model=WordingSearchResponse,
    summary="Retrieve policy-wording clauses for the coverage check (SYSTEM, POL-BR-22)",
    responses=_problem(401, 403, 422),
)
def search_policy_wordings(body: WordingSearchRequest, principal: System, wordings: Wordings) -> WordingSearchResponse:
    return WordingSearchResponse.of(
        wordings.search(principal, policy_type=body.policy_type, query=body.query, category=body.category, k=body.k)
    )


@internal.post(
    "/jobs/expire-policies",
    response_model=ExpiryJobResponse,
    summary="Run the expiry sweep (FR-POL-06)",
    responses=_problem(401, 403),
)
def run_expiry_job(_: SystemOrAdmin, service: Service) -> ExpiryJobResponse:
    return ExpiryJobResponse(expired=service.expire_due_policies())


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
