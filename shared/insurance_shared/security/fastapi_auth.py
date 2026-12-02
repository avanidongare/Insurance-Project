"""FastAPI authentication / authorisation dependencies.

The app must set ``app.state.token_service`` (a :class:`TokenService`).
"""

from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from insurance_shared.errors import Forbidden, Unauthorized
from insurance_shared.security.principal import Principal, Role
from insurance_shared.security.tokens import TokenService

_bearer = HTTPBearer(auto_error=False, description="JWT issued by customer-service /api/v1/auth/token")


def get_current_principal(
    request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise Unauthorized("Authentication required.")
    token_service: TokenService = request.app.state.token_service
    return token_service.decode(credentials.credentials)


def require_roles(*roles: Role) -> Callable[..., Principal]:
    """Dependency factory: authenticated principal whose role is one of ``roles``."""

    def _dependency(principal: Principal = Depends(get_current_principal)) -> Principal:
        if not principal.has_role(*roles):
            raise Forbidden("You do not have permission to perform this action.")
        return principal

    return _dependency
