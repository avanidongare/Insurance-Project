"""HTTP routes — customer inbox (FR-NOT-02, NOT-BR-11) and probes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role
from notification_service import SERVICE_NAME
from notification_service.api.schemas import HealthResponse, NotificationPage, NotificationResponse, ProblemDetail
from notification_service.application.services import NotificationApplicationService


def _problem(*codes: int) -> dict[int | str, dict]:
    return {code: {"model": ProblemDetail, "content": {"application/problem+json": {}}} for code in codes}


def get_service(request: Request) -> NotificationApplicationService:
    return request.app.state.notification_service


Service = Annotated[NotificationApplicationService, Depends(get_service)]
Customer = Annotated[Principal, Depends(require_roles(Role.CUSTOMER))]

notifications = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])
health = APIRouter(tags=["health"])


@notifications.get(
    "",
    response_model=NotificationPage,
    summary="List own in-app notifications (FR-NOT-02)",
    responses=_problem(401, 403, 422),
)
def list_notifications(
    principal: Customer,
    service: Service,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> NotificationPage:
    return NotificationPage.of(service.list_inbox(principal, unread_only=unread_only, limit=limit, offset=offset))


@notifications.post(
    "/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Mark a notification as read (FR-NOT-02, NOT-BR-12)",
    responses=_problem(401, 403, 404),
)
def mark_read(notification_id: str, principal: Customer, service: Service) -> NotificationResponse:
    return NotificationResponse.of(service.mark_read(principal, notification_id))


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
