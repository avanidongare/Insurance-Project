"""HTTP routes — thin adapters over the application service (specs/api-spec.md)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from claim_service import SERVICE_NAME
from claim_service.api.schemas import (
    AvailableCoverResponse,
    ClaimPage,
    ClaimResponse,
    CoverageResponse,
    DecisionRecommendationResponse,
    HealthResponse,
    HistoryEntryResponse,
    PolicyId,
    ProblemDetail,
    StatusName,
    SubmitClaimRequest,
    SupportChatRequest,
    SupportChatResponse,
    TransitionRequest,
)
from claim_service.application.dto import ClaimFilters, SubmitClaimCommand, TransitionCommand
from claim_service.application.services import STAFF, ClaimApplicationService
from claim_service.domain.entities import ClaimStatus
from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> ClaimApplicationService:
    return request.app.state.claim_service


Service = Annotated[ClaimApplicationService, Depends(get_service)]
Customer = Annotated[Principal, Depends(require_roles(Role.CUSTOMER))]
Reader = Annotated[Principal, Depends(require_roles(Role.CUSTOMER, Role.ADJUSTER, Role.ADMIN))]
Staff = Annotated[Principal, Depends(require_roles(Role.ADJUSTER, Role.ADMIN))]

claims = APIRouter(prefix="/api/v1/claims", tags=["claims"])
policies = APIRouter(prefix="/api/v1/policies", tags=["claims"])
support = APIRouter(prefix="/api/v1/support", tags=["support"])
health = APIRouter(tags=["health"])


def _out(claim, principal: Principal) -> ClaimResponse:  # type: ignore[no-untyped-def]
    return ClaimResponse.of(claim, staff=principal.role in STAFF)


@support.post(
    "/chat",
    response_model=SupportChatResponse,
    summary="Customer support answers about an authorized claim",
    responses=_problem(401, 403, 404, 422, 503),
)
def support_chat(body: SupportChatRequest, principal: Reader, service: Service) -> SupportChatResponse:
    reply = service.support_chat(principal, body.question, body.claim_id)
    return SupportChatResponse(
        answered=reply.answered,
        answer=reply.answer,
        claim_id=reply.claim_id,
        status=reply.status.value if reply.status else None,
        ai_backend=reply.ai_backend,
    )


@claims.post(
    "",
    response_model=ClaimResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a claim (FR-CLM-01, BR-01, BR-02)",
    responses=_problem(401, 403, 404, 409, 422, 503),
)
def submit_claim(body: SubmitClaimRequest, principal: Customer, service: Service, response: Response) -> ClaimResponse:
    claim = service.submit(
        principal,
        SubmitClaimCommand(
            policy_id=body.policy_id,
            incident_date=body.incident_date,
            incident_time=body.incident_time,
            incident_location=body.incident_location,
            description=body.description,
            claim_amount=body.claim_amount,
            fir_number=body.fir_number,
            has_witness=body.has_witness,
            injury_involved=body.injury_involved,
        ),
    )
    response.headers["Location"] = f"/api/v1/claims/{claim.id}"
    return _out(claim, principal)


@claims.get("", response_model=ClaimPage, summary="List / track claims (FR-CLM-03)", responses=_problem(401, 403, 422))
def list_claims(
    principal: Reader,
    service: Service,
    status_filter: Annotated[StatusName | None, Query(alias="status")] = None,
    policy_id: Annotated[PolicyId | None, Query()] = None,
    customer_id: Annotated[str | None, Query(max_length=36)] = None,
    fraud_review_required: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ClaimPage:
    page = service.list_claims(
        principal,
        ClaimFilters(
            status=ClaimStatus(status_filter) if status_filter else None,
            policy_id=policy_id,
            customer_id=customer_id,
            fraud_review_required=fraud_review_required,
        ),
        limit=limit,
        offset=offset,
    )
    return ClaimPage(items=[_out(c, principal) for c in page.items], total=page.total, limit=limit, offset=offset)


@claims.get("/{claim_id}", response_model=ClaimResponse, summary="Get a claim", responses=_problem(401, 403, 404))
def get_claim(claim_id: str, principal: Reader, service: Service) -> ClaimResponse:
    return _out(service.get_claim(principal, claim_id), principal)


@claims.get(
    "/{claim_id}/history",
    response_model=list[HistoryEntryResponse],
    summary="Claim status timeline (FR-CLM-03)",
    responses=_problem(401, 403, 404),
)
def get_claim_history(claim_id: str, principal: Reader, service: Service) -> list[HistoryEntryResponse]:
    return [HistoryEntryResponse.of(h) for h in service.get_history(principal, claim_id)]


@claims.get(
    "/{claim_id}/coverage",
    response_model=CoverageResponse,
    summary="Advisory coverage check with cited policy clauses (FR-CLM-07, staff)",
    responses=_problem(401, 403, 404),
)
def get_claim_coverage(claim_id: str, principal: Staff, service: Service) -> CoverageResponse:
    return CoverageResponse.of(service.get_coverage(principal, claim_id))


@claims.post(
    "/{claim_id}/coverage",
    response_model=CoverageResponse,
    summary="Re-run the coverage check (FR-CLM-07, staff)",
    responses=_problem(401, 403, 404, 503),
)
def recheck_claim_coverage(claim_id: str, principal: Staff, service: Service) -> CoverageResponse:
    return CoverageResponse.of(service.recheck_coverage(principal, claim_id))


@claims.get(
    "/{claim_id}/decision-recommendation",
    response_model=DecisionRecommendationResponse,
    summary="Advisory AI decision recommendation: ACCEPT / REJECT / REFER (FR-CLM-08, staff)",
    responses=_problem(401, 403, 404),
)
def get_decision_recommendation(claim_id: str, principal: Staff, service: Service) -> DecisionRecommendationResponse:
    return DecisionRecommendationResponse.of(service.get_decision(principal, claim_id))


@claims.post(
    "/{claim_id}/decision-recommendation",
    response_model=DecisionRecommendationResponse,
    summary="Run the AI decision recommendation on a claim in review (FR-CLM-08, staff)",
    responses=_problem(401, 403, 404, 409, 503),
)
def run_decision_recommendation(claim_id: str, principal: Staff, service: Service) -> DecisionRecommendationResponse:
    return DecisionRecommendationResponse.of(service.recommend_decision(principal, claim_id))


@claims.post(
    "/{claim_id}/transitions",
    response_model=ClaimResponse,
    summary="Adjudicate: change claim status (FR-CLM-04, BR-02, BR-04, BR-08)",
    responses=_problem(401, 403, 404, 409, 422),
)
def transition_claim(claim_id: str, body: TransitionRequest, principal: Staff, service: Service) -> ClaimResponse:
    claim = service.transition(
        principal,
        claim_id,
        TransitionCommand(
            to_status=ClaimStatus(body.to_status),
            reason=body.reason,
            approved_amount=body.approved_amount,
            settlement_reference=body.settlement_reference,
        ),
    )
    return _out(claim, principal)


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


@policies.get(
    "/{policy_id}/available-cover",
    response_model=AvailableCoverResponse,
    summary="Remaining cover of a policy for the claim form (FR-CLM-09, CLM-BR-38/39)",
    responses=_problem(401, 403, 404, 422, 503),
)
def available_cover(policy_id: PolicyId, principal: Reader, service: Service) -> AvailableCoverResponse:
    c = service.available_cover(principal, policy_id)
    return AvailableCoverResponse(
        policy_id=c.policy_id,
        sum_insured=c.sum_insured,
        approved_amount=c.approved_amount,
        pending_amount=c.pending_amount,
        available_cover=c.available_cover,
        term_start=c.term_start,
        term_end=c.term_end,
    )
