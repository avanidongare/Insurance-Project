"""HTTP routes — staff-only (FRD-BR-08)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from fraud_service import SERVICE_NAME
from fraud_service.api.schemas import AssessmentPage, AssessmentResponse, HealthResponse, ProblemDetail, ReviewRequest
from fraud_service.application.services import FraudApplicationService
from fraud_service.domain.entities import ReviewOutcome, ReviewStatus
from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> FraudApplicationService:
    return request.app.state.fraud_service


Service = Annotated[FraudApplicationService, Depends(get_service)]
Staff = Annotated[Principal, Depends(require_roles(Role.ADJUSTER, Role.ADMIN))]

fraud = APIRouter(prefix="/api/v1/fraud", tags=["fraud"])
health = APIRouter(tags=["health"])


@fraud.get(
    "/assessments",
    response_model=AssessmentPage,
    summary="Fraud review queue (FRD-BR-09)",
    responses=_problem(401, 403, 422),
)
def list_assessments(
    principal: Staff,
    service: Service,
    review_status: Literal["NOT_REQUIRED", "PENDING", "COMPLETED"] | None = None,
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] | None = None,
    requires_manual_review: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AssessmentPage:
    page = service.list(
        principal,
        review_status=ReviewStatus(review_status) if review_status else None,
        risk_level=risk_level,
        requires_manual_review=requires_manual_review,
        limit=limit,
        offset=offset,
    )
    return AssessmentPage(
        items=[AssessmentResponse.of(v) for v in page.items], total=page.total, limit=limit, offset=offset
    )


@fraud.get(
    "/assessments/{claim_id}",
    response_model=AssessmentResponse,
    summary="Fraud assessment of a claim (FR-FRD-01)",
    responses=_problem(401, 403, 404),
)
def get_assessment(claim_id: str, principal: Staff, service: Service) -> AssessmentResponse:
    return AssessmentResponse.of(service.get(principal, claim_id))


@fraud.post(
    "/assessments/{claim_id}/review",
    response_model=AssessmentResponse,
    summary="Record the fraud review outcome (FR-FRD-03, BR-04)",
    responses=_problem(401, 403, 404, 409, 422),
)
def review_assessment(claim_id: str, body: ReviewRequest, principal: Staff, service: Service) -> AssessmentResponse:
    return AssessmentResponse.of(service.review(principal, claim_id, ReviewOutcome(body.outcome), body.notes))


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
