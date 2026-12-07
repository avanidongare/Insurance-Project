"""HTTP security guardrails (skill.md SEC-15): security headers, body-size and media-type checks, rate limits.

Each service passes its own route rules (which routes are ``auth`` or ``ai``); this module only knows the mechanics.
Add the middleware *first* (innermost), so ``AccessAuditMiddleware`` and ``CorrelationIdMiddleware`` wrap it: a
blocked request is still audited (SEC-12) and its problem+json carries the correlation id.
"""

import json
import math
import re
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Literal

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from insurance_shared.logging import correlation_id_var
from insurance_shared.security.principal import Principal, Role

Bucket = Literal["auth", "ai"]
WINDOW_SECONDS = 60.0
_API_PREFIXES = ("/api/v1/", "/internal/")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
_MAX_TRACKED_KEYS = 50_000

BASE_HEADERS: tuple[tuple[str, str], ...] = (
    ("x-content-type-options", "nosniff"),
    ("x-frame-options", "DENY"),
    ("referrer-policy", "no-referrer"),
    ("permissions-policy", "camera=(), microphone=(), geolocation=()"),
    ("cross-origin-opener-policy", "same-origin"),
    ("cross-origin-resource-policy", "same-origin"),
)
API_HEADERS: tuple[tuple[str, str], ...] = (
    ("content-security-policy", "default-src 'none'; frame-ancestors 'none'"),
    ("cache-control", "no-store"),
)
HSTS = ("strict-transport-security", "max-age=31536000; includeSubDomains")


@dataclass(frozen=True, slots=True)
class RouteRule:
    """A route with its own treatment: a stricter rate-limit bucket, a larger body, or form uploads (``multipart``
    accepts ``multipart/form-data`` and ``application/x-www-form-urlencoded`` instead of JSON)."""

    method: str
    path: str  # regex, matched in full against the request path
    bucket: Bucket | None = None
    max_bytes: int | None = None
    multipart: bool = False
    _compiled: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_compiled", re.compile(self.path))

    def matches(self, method: str, path: str) -> bool:
        return method == self.method and self._compiled.fullmatch(path) is not None


@dataclass(frozen=True, slots=True)
class GuardPolicy:
    rate_limit_enabled: bool = True
    per_minute: int = 300
    auth_per_minute: int = 20
    ai_per_minute: int = 20
    max_request_bytes: int = 1_048_576
    hsts: bool = False
    rules: tuple[RouteRule, ...] = ()
    clock: Callable[[], float] = time.monotonic

    @classmethod
    def from_settings(cls, settings: object, rules: Iterable[RouteRule] = (), **overrides: object) -> "GuardPolicy":
        """Build from a ``BaseServiceSettings`` (the SEC-15 fields)."""
        values: dict = {
            "rate_limit_enabled": settings.rate_limit_enabled,  # type: ignore[attr-defined]
            "per_minute": settings.rate_limit_per_minute,  # type: ignore[attr-defined]
            "auth_per_minute": settings.auth_rate_limit_per_minute,  # type: ignore[attr-defined]
            "ai_per_minute": settings.ai_rate_limit_per_minute,  # type: ignore[attr-defined]
            "max_request_bytes": settings.max_request_bytes,  # type: ignore[attr-defined]
            "hsts": settings.env in {"staging", "production"},  # type: ignore[attr-defined]
            "rules": tuple(rules),
        }
        values.update(overrides)
        return cls(**values)

    def rule_for(self, method: str, path: str) -> RouteRule | None:
        return next((rule for rule in self.rules if rule.matches(method, path)), None)

    def limit_of(self, bucket: str) -> int:
        return {"auth": self.auth_per_minute, "ai": self.ai_per_minute}.get(bucket, self.per_minute)


class SlidingWindowLimiter:
    """Counts hits per (bucket, key) over the last ``WINDOW_SECONDS``. Thread-safe; memory is bounded."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = _MAX_TRACKED_KEYS) -> None:
        self._clock = clock
        self._max_keys = max_keys
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def hit(self, bucket: str, key: str, limit: int) -> int | None:
        """Record a hit; return None when allowed, else the seconds until the next one would be allowed."""
        now = self._clock()
        with self._lock:
            hits = self._hits.get((bucket, key))
            if hits is None:
                hits = self._hits[(bucket, key)] = deque()
                while len(self._hits) > self._max_keys:
                    self._hits.popitem(last=False)
            else:
                self._hits.move_to_end((bucket, key))
            while hits and hits[0] <= now - WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                return max(1, math.ceil(hits[0] + WINDOW_SECONDS - now))
            hits.append(now)
            return None


class _BodyTooLarge(HTTPException):
    """Raised while the body streams in; FastAPI re-raises HTTPExceptions, so the endpoint answers 413."""

    def __init__(self) -> None:
        super().__init__(status_code=413, detail="The request body is too large.")


class SecurityGuardMiddleware:
    """SEC-15. Reads ``app.state.token_service`` to key rate limits on the verified caller."""

    def __init__(self, app: ASGIApp, policy: GuardPolicy | None = None) -> None:
        self.app = app
        self.policy = policy or GuardPolicy()
        self.limiter = SlidingWindowLimiter(self.policy.clock)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")
        is_api = path.startswith(_API_PREFIXES)
        headers = _headers(scope)
        send = self._with_headers(send, is_api)
        rule = self.policy.rule_for(method, path)

        if is_api and (blocked := self._check_request(scope, method, path, headers, rule)) is not None:
            await blocked(send)
            return

        max_bytes = (rule.max_bytes if rule and rule.max_bytes else None) or self.policy.max_request_bytes
        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise _BodyTooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if started:
                raise
            await _problem(scope, 413, "payload_too_large", "The request body is too large.")(send)

    # ------------------------------------------------------------------ checks
    def _check_request(
        self, scope: Scope, method: str, path: str, headers: dict[str, str], rule: RouteRule | None
    ) -> Callable | None:
        max_bytes = (rule.max_bytes if rule and rule.max_bytes else None) or self.policy.max_request_bytes
        length = headers.get("content-length", "")
        if length.isdigit() and int(length) > max_bytes:
            return _problem(scope, 413, "payload_too_large", "The request body is too large.")

        has_body = (length.isdigit() and int(length) > 0) or "transfer-encoding" in headers
        if method in _BODY_METHODS and has_body:
            media = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            forms = {"multipart/form-data", "application/x-www-form-urlencoded"}
            allowed = forms if rule and rule.multipart else {"application/json"}
            if media not in allowed and not ("application/json" in allowed and media.endswith("+json")):
                return _problem(
                    scope, 415, "unsupported_media_type", f"Content-Type must be {' or '.join(sorted(allowed))}."
                )

        if not self.policy.rate_limit_enabled or path.startswith("/internal/"):
            return None
        principal = _principal(scope, headers)
        if principal is not None and principal.role == Role.SYSTEM:
            return None
        client = scope.get("client")
        ip = client[0] if client else "unknown"
        caller = f"sub:{principal.subject}" if principal else f"ip:{ip}"
        checks: list[tuple[str, str]] = [("default", caller)]
        if rule and rule.bucket == "auth":
            checks.append(("auth", f"ip:{ip}"))
        elif rule and rule.bucket == "ai":
            checks.append(("ai", caller))
        for bucket, key in checks:
            retry_after = self.limiter.hit(bucket, key, self.policy.limit_of(bucket))
            if retry_after is not None:
                return _problem(
                    scope,
                    429,
                    "rate_limited",
                    f"Too many requests. Please wait {retry_after} seconds and try again.",
                    extra_headers=[("retry-after", str(retry_after))],
                )
        return None

    # ------------------------------------------------------------------ response headers
    def _with_headers(self, send: Send, is_api: bool) -> Send:
        hsts = self.policy.hsts

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                for name, value in BASE_HEADERS + (API_HEADERS if is_api else ()) + ((HSTS,) if hsts else ()):
                    if name not in out:
                        out[name] = value
                if "server" in out:
                    del out["server"]
            await send(message)

        return wrapped


def _headers(scope: Scope) -> dict[str, str]:
    return {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in scope.get("headers", [])}


def _principal(scope: Scope, headers: dict[str, str]) -> Principal | None:
    scheme, _, credentials = headers.get("authorization", "").partition(" ")
    app = scope.get("app")
    service = getattr(getattr(app, "state", None), "token_service", None)
    if scheme.lower() != "bearer" or not credentials or service is None:
        return None
    try:
        return service.decode(credentials)
    except Exception:  # noqa: BLE001 - an invalid token is limited by client IP; the endpoint answers 401
        return None


def _problem(
    scope: Scope, status: int, error_type: str, detail: str, extra_headers: list[tuple[str, str]] | None = None
) -> Callable:
    titles = {413: "Content Too Large", 415: "Unsupported Media Type", 429: "Too Many Requests"}
    body = json.dumps(
        {
            "type": error_type,
            "title": titles[status],
            "status": status,
            "detail": detail,
            "instance": scope.get("path", ""),
            "correlation_id": (scope.get("state") or {}).get("correlation_id") or correlation_id_var.get(),
            "errors": None,
        }
    ).encode()
    raw = [
        (b"content-type", b"application/problem+json"),
        (b"content-length", str(len(body)).encode()),
        *[(k.encode(), v.encode()) for k, v in extra_headers or []],
    ]

    async def respond(send: Send) -> None:
        await send({"type": "http.response.start", "status": status, "headers": raw})
        await send({"type": "http.response.body", "body": body})

    return respond
