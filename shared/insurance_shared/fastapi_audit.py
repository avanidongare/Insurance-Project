"""FastAPI wiring of the access audit (skill.md SEC-12): one row per API request, and the ADMIN read endpoint.

The app must set ``app.state.access_auditor`` (an :class:`AccessAuditor`) and ``app.state.token_service``.
Add the middleware *before* ``CorrelationIdMiddleware`` so the correlation id is already set when it runs.
"""

from datetime import datetime
from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from insurance_shared.audit import AccessAuditor, outcome_for
from insurance_shared.logging import correlation_id_var
from insurance_shared.security.fastapi_auth import require_roles
from insurance_shared.security.principal import Principal, Role

_AUDITED_PREFIXES = ("/api/v1/", "/internal/")
_ACTIONS = {"GET": "read", "HEAD": "read", "POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete"}
_NOT_RESOURCES = frozenset({"api", "v1", "internal", "me"})


def _singular(segment: str) -> str:
    word = segment.replace("-", "_")
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if word.endswith("s") else word


def resource_of(
    route: str | None, path_params: dict, actor_id: str | None, location: str | None
) -> tuple[str | None, str | None]:
    """Resource type and id of a request: the first ``*_id`` path parameter, ``/me`` = the caller's own record,
    else the collection named by the route, with the id of a created record taken from the ``Location`` header."""
    for name, value in path_params.items():
        if name.endswith("_id"):
            return name[:-3], str(value)
    segments = [s for s in (route or "").split("/") if s and not s.startswith("{")]
    if "me" in segments:
        index = segments.index("me")
        return (_singular(segments[index - 1]) if index else "self"), actor_id
    named = [s for s in segments if s not in _NOT_RESOURCES]
    rtype = _singular(named[0]) if named else None
    rid = location.rstrip("/").rsplit("/", 1)[-1] if location else None
    return rtype, rid


class AccessAuditMiddleware:
    """Records every ``/api/v1/*`` and ``/internal/*`` request, reads included, with its outcome (SEC-12)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(_AUDITED_PREFIXES) or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        captured: dict = {"status": 500, "location": None}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
                for name, value in message.get("headers", []):
                    if name.lower() == b"location":
                        captured["location"] = value.decode("latin-1")
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            await self._record(scope, captured["status"], captured["location"])

    @staticmethod
    async def _record(scope: Scope, status: int, location: str | None) -> None:
        state = scope["app"].state
        auditor: AccessAuditor | None = getattr(state, "access_auditor", None)
        if auditor is None:
            return
        actor_id, actor_role = _principal(scope, state)
        route_obj = scope.get("route")
        route = getattr(route_obj, "path", None) or scope.get("path")
        rtype, rid = resource_of(route, scope.get("path_params") or {}, actor_id, location)
        method = scope.get("method", "GET")
        await anyio.to_thread.run_sync(
            lambda: auditor.record(
                action=_ACTIONS.get(method, "read"),
                outcome=outcome_for(status),
                actor_id=actor_id,
                actor_role=actor_role,
                method=method,
                route=route,
                resource_type=rtype,
                resource_id=rid,
                status_code=status,
                correlation_id=(scope.get("state") or {}).get("correlation_id") or correlation_id_var.get(),
            )
        )


def _principal(scope: Scope, state: object) -> tuple[str | None, str | None]:
    token = ""
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            token = value.decode("latin-1")
            break
    scheme, _, credentials = token.partition(" ")
    service = getattr(state, "token_service", None)
    if scheme.lower() != "bearer" or not credentials or service is None:
        return None, None
    try:
        principal: Principal = service.decode(credentials)
    except Exception:  # noqa: BLE001 - an invalid token is recorded as an anonymous, denied request
        return None, None
    return principal.subject, str(principal.role)


class AccessEntryOut(BaseModel):
    id: str
    occurred_at: datetime
    actor_id: str | None
    actor_role: str | None
    action: str
    method: str | None
    route: str | None
    resource_type: str | None
    resource_id: str | None
    status_code: int | None
    outcome: str
    detail: str | None
    correlation_id: str | None


class AccessLogPage(BaseModel):
    items: list[AccessEntryOut]
    total: int
    limit: int
    offset: int


class _Problem(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    instance: str
    correlation_id: str | None = None
    errors: list[dict] | None = None


def access_log_router() -> APIRouter:
    """``GET /api/v1/access-log`` (ADMIN): this service's audit trail, newest first (SEC-12)."""
    router = APIRouter(prefix="/api/v1", tags=["audit"])
    problem = {"model": _Problem, "content": {"application/problem+json": {}}}

    @router.get(
        "/access-log",
        response_model=AccessLogPage,
        summary="Access audit log of this service (ADMIN, SEC-12)",
        responses={401: problem, 403: problem, 422: problem},
    )
    def list_access_log(
        request: Request,
        _: Annotated[Principal, Depends(require_roles(Role.ADMIN))],
        actor_id: Annotated[str | None, Query(max_length=64)] = None,
        resource_id: Annotated[str | None, Query(max_length=64)] = None,
        action: Annotated[Literal["read", "create", "update", "delete", "ai_input"] | None, Query()] = None,
        since: datetime | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> AccessLogPage:
        auditor: AccessAuditor = request.app.state.access_auditor
        items, total = auditor.query(
            actor_id=actor_id, resource_id=resource_id, action=action, since=since, limit=limit, offset=offset
        )
        return AccessLogPage(
            items=[AccessEntryOut.model_validate(item, from_attributes=True) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    return router
