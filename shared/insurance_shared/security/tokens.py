"""JWT issuing and verification (SEC-01)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from insurance_shared.errors import Unauthorized
from insurance_shared.security.principal import Principal, Role


class InvalidToken(Unauthorized):
    error_type = "invalid_token"


@dataclass(frozen=True, slots=True)
class TokenSettings:
    secret: str
    issuer: str
    audience: str
    expires_minutes: int = 30
    algorithm: str = "HS256"


@dataclass(frozen=True, slots=True)
class IssuedToken:
    access_token: str
    expires_in: int
    token_id: str


class TokenService:
    def __init__(self, settings: TokenSettings) -> None:
        self._s = settings

    def issue(self, subject: str, role: Role, now: datetime | None = None) -> IssuedToken:
        issued_at = now or datetime.now(UTC)
        expires_at = issued_at + timedelta(minutes=self._s.expires_minutes)
        token_id = str(uuid.uuid4())
        claims = {
            "sub": subject,
            "role": str(role),
            "iss": self._s.issuer,
            "aud": self._s.audience,
            "iat": int(issued_at.timestamp()),
            "exp": int(expires_at.timestamp()),
            "jti": token_id,
        }
        token = jwt.encode(claims, self._s.secret, algorithm=self._s.algorithm)
        return IssuedToken(token, self._s.expires_minutes * 60, token_id)

    def decode(self, token: str) -> Principal:
        try:
            claims = jwt.decode(
                token,
                self._s.secret,
                algorithms=[self._s.algorithm],  # pinned: never trust the header's alg
                audience=self._s.audience,
                issuer=self._s.issuer,
                options={"require": ["sub", "role", "exp", "iat", "iss", "aud"]},
            )
            role = Role(claims["role"])
        except (jwt.PyJWTError, ValueError) as exc:
            raise InvalidToken("The access token is invalid or expired.") from exc
        return Principal(subject=str(claims["sub"]), role=role, token_id=claims.get("jti"))


class ServiceTokenProvider:
    """Caches a SYSTEM token for service-to-service calls; re-issues it 5 minutes before expiry."""

    def __init__(self, token_service: TokenService, subject: str, refresh_margin_seconds: int = 300) -> None:
        self._service = token_service
        self._subject = subject
        self._margin = refresh_margin_seconds
        self._token: str | None = None
        self._expires_at = datetime.min.replace(tzinfo=UTC)

    def __call__(self) -> str:
        now = datetime.now(UTC)
        if self._token is None or now >= self._expires_at - timedelta(seconds=self._margin):
            issued = self._service.issue(self._subject, Role.SYSTEM, now=now)
            self._token = issued.access_token
            self._expires_at = now + timedelta(seconds=issued.expires_in)
        return self._token
